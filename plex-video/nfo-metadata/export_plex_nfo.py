#!/usr/bin/env python3
"""Export Plex metadata to offline NFOs, optional artwork, and Matroska tags."""

import argparse
import base64
import hashlib
import html
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

from PIL import Image, UnidentifiedImageError


VIDEO_SUFFIXES = {
    ".avi",
    ".flv",
    ".m4v",
    ".mkv",
    ".mp4",
    ".mpg",
    ".mpeg",
    ".ogm",
    ".ts",
    ".webm",
    ".wmv",
}
XML_HEADER = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
ARTWORK_PROVIDER_PRIORITY = {
    "tmdb": 0,
    "themoviedb": 0,
    "tvdb": 1,
    "thetvdb": 1,
    "plex": 2,
    "fanarttv": 3,
    "imdb": 4,
}
ARTWORK_MATCH_MAX_DHASH = 2
ARTWORK_MATCH_MAX_MEAN_DIFFERENCE = 8.0
ARTWORK_MATCH_MAX_ASPECT_DELTA = 0.08
ARTWORK_KINDS = (
    "poster",
    "fanart",
    "banner",
    "clearart",
    "clearlogo",
    "discart",
    "keyart",
    "landscape",
    "logo",
    "characterart",
    "squareart",
)
ARTWORK_EXTENSIONS = {
    "JPEG": ".jpg",
    "PNG": ".png",
    "WEBP": ".webp",
    "GIF": ".gif",
}
MAX_ARTWORK_BYTES = 25_000_000
CREW_TYPES = ("Director", "Writer", "Producer", "Composer", "Editor", "Camera", "Other")
EXPORT_FORMAT_VERSION = 5
COLLECT_PLEX_SCRIPT = r"""
import base64
import json
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import time
from concurrent.futures import ThreadPoolExecutor

rating_key, preferences, plex_url, episode_workers, item_type = sys.argv[1:]
token = ET.parse(preferences).getroot().attrib["PlexOnlineToken"]
base = plex_url.rstrip("/")
headers = {"Accept": "application/json", "X-Plex-Token": token}


def get_json(path, allow_not_found=False):
    last_error = None
    for attempt in range(3):
        request = urllib.request.Request(base + path, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)["MediaContainer"]
        except urllib.error.HTTPError as exc:
            if allow_not_found and exc.code == 404:
                return {}
            last_error = exc
        except (OSError, TimeoutError) as exc:
            last_error = exc
        if attempt < 2:
            time.sleep(attempt + 1)
    raise last_error


def selected_image_path(item, image_type, field=None):
    for image in item.get("Image", []):
        if image.get("type") == image_type and image.get("url"):
            return image["url"]
    if field:
        return item.get(field)
    return None


def get_image(path):
    if not path:
        return b""
    last_error = None
    for attempt in range(3):
        request = urllib.request.Request(
            base + path,
            headers={"X-Plex-Token": token},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return b""
            last_error = exc
        except (OSError, TimeoutError) as exc:
            last_error = exc
        if attempt < 2:
            time.sleep(attempt + 1)
    raise last_error


item_container = get_json(
    f"/library/metadata/{rating_key}?includeGuids=1&includeMeta=1"
)
items = item_container.get("Metadata", [])
if len(items) != 1:
    raise ValueError(
        f"Expected one Plex {item_type} for rating key {rating_key}"
    )
item = items[0]
episodes_container = (
    get_json(
        f"/library/metadata/{rating_key}/allLeaves?includeGuids=1"
    )
    if item_type == "show"
    else {"Metadata": []}
)


def get_episode(item):
    episode_key = item["ratingKey"]
    detail = get_json(
        f"/library/metadata/{episode_key}"
        "?includeGuids=1&includeMeta=1&includeChapters=1"
    )
    metadata = detail.get("Metadata", [])
    if len(metadata) != 1:
        raise ValueError(
            f"Expected one Plex episode for rating key {episode_key}"
        )
    return metadata[0]


if item_type == "show":
    with ThreadPoolExecutor(max_workers=max(1, int(episode_workers))) as executor:
        episodes = list(
            executor.map(
                get_episode,
                episodes_container.get("Metadata", []),
            )
        )
else:
    episodes = []
artwork_specs = {
    "poster": ("coverPoster", "thumb", "posters"),
    "fanart": ("background", "art", "arts"),
    "clearlogo": ("clearLogo", None, "clearLogos"),
    "banner": ("banner", "banner", "banners"),
    "clearart": ("clearArt", None, "clearArts"),
    "keyart": ("keyArt", None, "keyArts"),
    "landscape": ("thumb", None, "thumbs"),
    "logo": ("logo", None, "logos"),
    "characterart": ("characterArt", None, "characterArts"),
    "squareart": ("backgroundSquare", None, "squareArts"),
}
selected_artwork = {}
for kind, (image_type, field, endpoint) in artwork_specs.items():
    source = selected_image_path(item, image_type, field)
    selected_artwork[kind] = {
        "source": source,
        "selected_base64": base64.b64encode(
            get_image(source)
        ).decode("ascii"),
        "candidates": (
            get_json(
                f"/library/metadata/{rating_key}/{endpoint}",
                allow_not_found=True,
            ).get("Metadata", [])
            if source
            else []
        ),
    }
seasons_container = (
    get_json(
        f"/library/metadata/{rating_key}/children?includeGuids=1"
    )
    if item_type == "show"
    else {"Metadata": []}
)
seasons = []
for season in seasons_container.get("Metadata", []):
    if season.get("type") != "season":
        continue
    poster_source = selected_image_path(season, "coverPoster", "thumb")
    seasons.append(
        {
            "metadata": season,
            "selected_base64": base64.b64encode(
                get_image(poster_source)
            ).decode("ascii"),
            "candidates": (
                get_json(
                    f"/library/metadata/{season['ratingKey']}/posters",
                    allow_not_found=True,
                ).get("Metadata", [])
                if poster_source
                else []
            ),
        }
    )
print(
    json.dumps(
        {
            "item_type": item_type,
            "item": item,
            "show": item if item_type == "show" else None,
            "movie": item if item_type == "movie" else None,
            "episodes": episodes,
            "artwork": selected_artwork,
            "seasons": seasons,
        }
    )
)
"""


@dataclass(frozen=True)
class ExportTarget:
    kind: str
    path: Path
    content: bytes


class ArtworkResolutionError(RuntimeError):
    pass


@dataclass(frozen=True)
class ArtworkImage:
    filename: str
    content: bytes
    source: str
    width: int
    height: int


def clean_xml_text(value):
    if value is None:
        return ""
    text = str(value)
    return "".join(
        character
        for character in text
        if ord(character) in (9, 10, 13)
        or 0x20 <= ord(character) <= 0xD7FF
        or 0xE000 <= ord(character) <= 0xFFFD
        or 0x10000 <= ord(character) <= 0x10FFFF
    )


def add_text(parent, name, value):
    if value is None:
        return
    text = clean_xml_text(value)
    if not text:
        return
    child = ET.SubElement(parent, name)
    child.text = text


def add_tag_values(parent, item, source_key, destination_key):
    for tag in item.get(source_key, []):
        add_text(parent, destination_key, tag.get("tag"))


def external_ids(item):
    result = {}
    for guid in item.get("Guid", []):
        value = guid.get("id", "")
        if "://" not in value:
            continue
        source, identifier = value.split("://", 1)
        if source in {"imdb", "tmdb", "tvdb"} and identifier:
            result[source] = identifier
    return result


def load_supplements(path):
    if path is None:
        return {}
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if (
        not isinstance(document, dict)
        or document.get("schema") != 1
        or not isinstance(document.get("items"), dict)
        or any(not isinstance(value, dict) for value in document["items"].values())
    ):
        raise ValueError("Supplement file requires schema 1 and an items object")
    return document["items"]


def supplement_fingerprint(supplement):
    if supplement is None:
        return None
    content = json.dumps(supplement, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(content).hexdigest()


def require_public_https_url(url):
    if not isinstance(url, str):
        raise ValueError("Supplement source and artwork URLs must be HTTPS strings")
    parts = urllib.parse.urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
        or any(
            name.casefold() in {"x-plex-token", "token", "api_key", "apikey", "api-key"}
            for name, _value in urllib.parse.parse_qsl(parts.query)
        )
    ):
        raise ValueError(
            "Supplement URLs must be public HTTPS URLs without credentials"
        )


def apply_metadata_supplements(
    item, artwork_urls, *, item_type, supplements, selected_artwork
):
    key = f"{item_type}:{item['ratingKey']}"
    if key not in supplements:
        return item, artwork_urls
    supplement = supplements[key]
    if not isinstance(supplement, dict):
        raise ValueError(f"Supplement {key} must be an object")
    expected_ids = supplement.get("external_ids")
    actual_ids = external_ids(item)
    if (
        not isinstance(expected_ids, dict)
        or not expected_ids
        or any(
            source not in actual_ids or str(identifier) != actual_ids[source]
            for source, identifier in expected_ids.items()
        )
    ):
        raise ValueError(f"Supplement identity does not match Plex item {key}")
    crew = supplement.get("crew", {})
    artwork = supplement.get("artwork", {})
    if not isinstance(crew, dict) or not isinstance(artwork, dict):
        raise ValueError(f"Supplement {key} requires crew/artwork objects")
    enriched = dict(item)
    resolved = dict(artwork_urls)
    provenance = []
    for kind, people in crew.items():
        if kind not in CREW_TYPES or not isinstance(people, list) or not people:
            raise ValueError(f"Invalid supplemental crew field in {key}: {kind}")
        values = []
        sources = []
        for person in people:
            if (
                not isinstance(person, dict)
                or not isinstance(person.get("name"), str)
                or not person["name"].strip()
                or not isinstance(person.get("role", ""), str)
            ):
                raise ValueError(f"Invalid supplemental {kind} credit in {key}")
            require_public_https_url(person.get("source"))
            values.append({"tag": person["name"], "role": person.get("role", "")})
            sources.append({"field": kind, **person})
        if not item.get(kind):
            enriched[kind] = values
            provenance.extend(sources)
    for kind, image in artwork.items():
        if kind not in ARTWORK_KINDS or not isinstance(image, dict):
            raise ValueError(f"Invalid supplemental artwork field in {key}: {kind}")
        require_public_https_url(image.get("url"))
        require_public_https_url(image.get("source"))
        selected = selected_artwork.get(kind, {})
        if kind not in resolved and not (
            selected.get("source") or selected.get("selected_base64")
        ):
            resolved[kind] = image["url"]
            provenance.append({"field": kind, **image})
    enriched["_metadata_supplements"] = provenance
    enriched["_supplement_fingerprint"] = supplement_fingerprint(supplement)
    return enriched, resolved


def add_metadata_sources(parent, item):
    sources = item.get("_metadata_supplements", [])
    if not sources:
        return
    node = ET.SubElement(
        parent, "metadata_sources", {"primary": "Plex", "supplements": "reviewed"}
    )
    for source in sources:
        attributes = {"field": source["field"]}
        for key in ("name", "role", "url"):
            if source.get(key):
                attributes[key] = clean_xml_text(source[key])
        ET.SubElement(node, "source", attributes).text = source["source"]


def require_supplement_configuration(item, root):
    if item.get("_supplement_fingerprint"):
        return
    has_sources = root.find("metadata_sources/source") is not None
    has_embedded_sources = any(
        node.findtext("Name") == "PLEX_METADATA_SUPPLEMENTS_JSON"
        and node.findtext("String") not in {None, "", "[]"}
        for node in root.findall("Tag/Simple")
    )
    if has_sources or has_embedded_sources:
        raise ValueError(
            "Existing reviewed metadata requires its matching --supplements "
            f"entry for Plex item {item['ratingKey']}"
        )


def add_external_ids(parent, item):
    ids = external_ids(item)
    default_source = "tmdb" if "tmdb" in ids else next(iter(ids), None)
    for source in ("tmdb", "tvdb", "imdb"):
        if source not in ids:
            continue
        attributes = {"type": source}
        if source == default_source:
            attributes["default"] = "true"
        node = ET.SubElement(parent, "uniqueid", attributes)
        node.text = ids[source]


def add_actors(parent, item):
    for index, actor in enumerate(item.get("Role", [])):
        actor_node = ET.SubElement(parent, "actor")
        add_text(actor_node, "name", actor.get("tag"))
        add_text(actor_node, "role", actor.get("role"))
        add_text(actor_node, "order", index)
        add_text(actor_node, "thumb", actor.get("thumb"))


def rating_provider(item):
    image = str(item.get("image") or "")
    if "://" in image:
        provider = image.split("://", 1)[0].lower()
        return {
            "themoviedb": "tmdb",
            "rottentomatoes": "rottentomatoes",
        }.get(provider, provider)
    return "plex"


def add_ratings(parent, item):
    values = []
    seen = set()
    selected_provider = rating_provider(
        {"image": item.get("audienceRatingImage")}
    )
    for source in item.get("Rating", []):
        value = source.get("value")
        provider = rating_provider(source)
        key = (provider, str(source.get("type") or ""))
        if value is None or key in seen:
            continue
        seen.add(key)
        values.append((provider, value, str(source.get("type") or "").lower()))
    if not values:
        value = item.get("audienceRating") or item.get("rating")
        if value is not None:
            values.append((selected_provider, value, "audience"))
    if not values:
        return

    selected_value = item.get("audienceRating")
    if selected_value is None:
        selected_value = item.get("rating")

    def matches_selected(value):
        if selected_value is None:
            return False
        try:
            return float(value) == float(selected_value)
        except (TypeError, ValueError):
            return str(value) == str(selected_value)

    default_index = min(
        range(len(values)),
        key=lambda index: (
            values[index][0] != selected_provider,
            not matches_selected(values[index][1]),
            values[index][2] != "audience",
            index,
        ),
    )
    ratings = ET.SubElement(parent, "ratings")
    for index, (provider, value, _rating_type) in enumerate(values):
        attributes = {"name": provider, "max": "10"}
        if index == default_index:
            attributes["default"] = "true"
        rating = ET.SubElement(ratings, "rating", attributes)
        add_text(rating, "value", value)


def add_headline_ratings(parent, item):
    add_text(parent, "rating", item.get("audienceRating") or item.get("rating"))
    for source in item.get("Rating", []):
        if str(source.get("type") or "").lower() == "critic":
            add_text(parent, "criticrating", source.get("value"))
            break


def add_user_rating(parent, item):
    add_text(parent, "userrating", item.get("userRating"))


def runtime_minutes(item):
    value = item.get("duration")
    if value is None:
        durations = [
            part.get("duration")
            for media in item.get("Media", [])
            for part in media.get("Part", [])
            if part.get("duration") is not None
        ]
        if durations:
            value = max(durations)
    if value is None:
        return None
    milliseconds = int(value)
    if milliseconds <= 0:
        return None
    return (milliseconds + 30_000) // 60_000


def selected_part(episode):
    selected_path = episode.get("_selected_part_file")
    for media in episode.get("Media", []):
        for part in media.get("Part", []):
            if not selected_path or part.get("file") == selected_path:
                return part
    return None


def add_stream_details(parent, episode):
    part = selected_part(episode)
    if not part:
        return
    streams = part.get("Stream", [])
    if not streams:
        return
    fileinfo = ET.SubElement(parent, "fileinfo")
    details = ET.SubElement(fileinfo, "streamdetails")
    for stream in streams:
        stream_type = int(stream.get("streamType") or 0)
        if stream_type == 1:
            node = ET.SubElement(details, "video")
            add_text(node, "codec", stream.get("codec"))
            width = stream.get("width")
            height = stream.get("height")
            add_text(node, "width", width)
            add_text(node, "height", height)
            if width and height:
                add_text(node, "aspect", f"{int(width) / int(height):.3f}")
            duration = part.get("duration")
            if duration:
                add_text(node, "durationinseconds", round(int(duration) / 1000))
            if stream.get("DOVIPresent") or stream.get("doviProfile"):
                add_text(node, "hdrtype", "dolbyvision")
            elif stream.get("HDR10PlusPresent") or stream.get("hdr10PlusProfile"):
                add_text(node, "hdrtype", "hdr10plus")
            elif stream.get("colorTrc") in {"smpte2084", "PQ", "pq"}:
                add_text(node, "hdrtype", "hdr10")
            elif stream.get("colorTrc") in {"arib-std-b67", "HLG", "hlg"}:
                add_text(node, "hdrtype", "hlg")
        elif stream_type == 2:
            node = ET.SubElement(details, "audio")
            add_text(node, "codec", stream.get("codec"))
            add_text(
                node,
                "language",
                stream.get("languageCode") or stream.get("languageTag"),
            )
            add_text(node, "channels", stream.get("channels"))
        elif stream_type == 3:
            node = ET.SubElement(details, "subtitle")
            add_text(
                node,
                "language",
                stream.get("languageCode") or stream.get("languageTag"),
            )
            add_text(node, "codec", stream.get("codec"))


def finish_xml(root):
    ET.indent(root, space="  ")
    body = ET.tostring(root, encoding="utf-8", short_empty_elements=True)
    return XML_HEADER + body + b"\n"


def add_show_artwork(root, artwork_urls):
    poster_url = artwork_urls.get("poster")
    if poster_url:
        poster = ET.SubElement(root, "thumb", {"aspect": "poster"})
        poster.text = poster_url

    fanart_url = artwork_urls.get("fanart")
    if fanart_url:
        fanart = ET.SubElement(root, "fanart")
        add_text(fanart, "thumb", fanart_url)

    for kind in (
        "banner",
        "clearart",
        "clearlogo",
        "discart",
        "keyart",
        "landscape",
        "logo",
        "characterart",
        "squareart",
    ):
        url = artwork_urls.get(kind)
        if url:
            node = ET.SubElement(root, "thumb", {"aspect": kind})
            node.text = url

    for season, url in sorted(artwork_urls.get("season_posters", {}).items()):
        node = ET.SubElement(
            root,
            "thumb",
            {
                "aspect": "poster",
                "type": "season",
                "season": str(season),
            },
        )
        node.text = url


def build_show_nfo(show, poster_url=None, artwork_urls=None):
    root = ET.Element("tvshow")
    add_text(root, "title", show.get("title"))
    add_text(root, "originaltitle", show.get("originalTitle"))
    add_text(root, "plot", show.get("summary"))
    add_text(root, "mpaa", show.get("contentRating"))
    add_text(root, "year", show.get("year"))
    add_text(root, "premiered", show.get("originallyAvailableAt"))
    add_text(root, "status", show.get("status"))
    add_text(root, "studio", show.get("studio"))
    add_text(root, "runtime", runtime_minutes(show))
    add_ratings(root, show)
    add_headline_ratings(root, show)
    add_user_rating(root, show)
    add_tag_values(root, show, "Genre", "genre")
    add_tag_values(root, show, "Country", "country")
    add_external_ids(root, show)
    add_creators(root, show)
    add_actors(root, show)
    selected_artwork = dict(artwork_urls or {})
    if poster_url and "poster" not in selected_artwork:
        selected_artwork["poster"] = poster_url
    add_show_artwork(root, selected_artwork)
    add_metadata_sources(root, show)
    return finish_xml(root)


def episode_details(episode):
    root = ET.Element("episodedetails")
    add_text(root, "title", episode.get("title"))
    add_text(root, "originaltitle", episode.get("originalTitle"))
    add_text(root, "season", episode.get("parentIndex"))
    add_text(root, "episode", episode.get("index"))
    add_text(root, "plot", episode.get("summary"))
    add_text(root, "mpaa", episode.get("contentRating"))
    add_text(root, "year", episode.get("year"))
    add_text(root, "aired", episode.get("originallyAvailableAt"))
    add_text(root, "runtime", runtime_minutes(episode))
    add_ratings(root, episode)
    add_headline_ratings(root, episode)
    add_user_rating(root, episode)
    thumb = str(episode.get("thumb") or "")
    if thumb.startswith("https://"):
        add_text(root, "thumb", thumb)
    add_external_ids(root, episode)
    add_creators(root, episode)
    add_actors(root, episode)
    add_stream_details(root, episode)
    return root


def build_episode_nfo(episodes):
    blocks = []
    for episode in episodes:
        root = episode_details(episode)
        ET.indent(root, space="  ")
        blocks.append(ET.tostring(root, encoding="utf-8"))
    return XML_HEADER + b"\n".join(blocks) + b"\n"


def crew_members(item):
    return [
        {
            "name": person["tag"],
            "type": kind,
            "role": (person.get("role") or "").strip() or kind,
            **{
                key: person[key]
                for key in ("thumb", "profile")
                if str(person.get(key) or "").startswith("https://")
            },
        }
        for kind in CREW_TYPES
        for person in item.get(kind, [])
        if person.get("tag")
    ]


def add_creators(parent, item):
    for director in item.get("Director", []):
        add_text(parent, "director", director.get("tag"))
    for writer in item.get("Writer", []):
        add_text(parent, "credits", writer.get("tag"))
    for producer in item.get("Producer", []):
        node = ET.SubElement(parent, "producer")
        add_text(node, "name", producer.get("tag"))
        add_text(node, "role", producer.get("role") or "Producer")
        add_text(node, "thumb", producer.get("thumb"))
        add_text(node, "profile", producer.get("profile"))
    for person in crew_members(item):
        node = ET.SubElement(parent, "crew")
        add_text(node, "name", person["name"])
        role = ET.SubElement(node, "role")
        role.text = person["type"]
        if person["role"]:
            role.set("subrole", clean_xml_text(person["role"]))
        for key in ("thumb", "profile"):
            add_text(node, key, person.get(key))


def build_movie_nfo(movie, artwork_urls=None):
    root = ET.Element("movie")
    add_text(root, "title", movie.get("title"))
    add_text(root, "originaltitle", movie.get("originalTitle"))
    add_text(root, "sorttitle", movie.get("titleSort"))
    add_text(root, "year", movie.get("year"))
    add_text(root, "premiered", movie.get("originallyAvailableAt"))
    add_text(root, "releasedate", movie.get("originallyAvailableAt"))
    add_text(root, "plot", movie.get("summary"))
    add_text(root, "tagline", movie.get("tagline"))
    add_text(root, "mpaa", movie.get("contentRating"))
    add_text(root, "runtime", runtime_minutes(movie))
    add_text(root, "studio", movie.get("studio"))
    add_ratings(root, movie)
    add_headline_ratings(root, movie)
    add_user_rating(root, movie)
    add_tag_values(root, movie, "Genre", "genre")
    add_tag_values(root, movie, "Country", "country")
    add_tag_values(root, movie, "Collection", "set")
    add_external_ids(root, movie)
    add_creators(root, movie)
    add_actors(root, movie)
    if not movie.get("_omit_stream_details"):
        add_stream_details(root, movie)
    selected_artwork = dict(artwork_urls or {})
    stem = movie.get("_artwork_stem") or Path(movie.get("_selected_part_file", "")).stem
    if stem:
        for kind, value in selected_artwork.items():
            if isinstance(value, str) and not urllib.parse.urlsplit(value).scheme:
                selected_artwork[kind] = f"{stem}-{value}"
    add_show_artwork(root, selected_artwork)
    add_metadata_sources(root, movie)
    return finish_xml(root)


def map_media_path(path, plex_prefix, filesystem_prefix):
    plex_path = Path(path)
    plex_root = Path(plex_prefix)
    try:
        relative = plex_path.relative_to(plex_root)
    except ValueError as exc:
        raise ValueError(f"Media path is outside {plex_prefix}: {path}") from exc
    return Path(filesystem_prefix) / relative


def episode_parts(episode):
    files = []
    for media in episode.get("Media", []):
        for part in media.get("Part", []):
            if part.get("file"):
                files.append(part["file"])
    return files


def show_locations(show, *, plex_prefix, filesystem_prefix, allowed_plex_root):
    allowed = Path(allowed_plex_root)
    locations = []
    for location in show.get("Location", []):
        path = location.get("path")
        if not path:
            continue
        plex_path = Path(path)
        try:
            plex_path.relative_to(allowed)
        except ValueError as exc:
            raise ValueError(
                f"Show location is outside allowed Plex root {allowed}: {path}"
            ) from exc
        mapped = map_media_path(
            path,
            plex_prefix=plex_prefix,
            filesystem_prefix=filesystem_prefix,
        )
        if mapped not in locations:
            locations.append(mapped)
    if not locations:
        raise ValueError(
            "The selected Plex show does not expose any media locations"
        )
    return locations


def build_plan(
    show,
    episodes,
    *,
    plex_prefix,
    filesystem_prefix,
    allowed_plex_root,
    poster_url=None,
    artwork_urls=None,
    missing_media=None,
):
    allowed = Path(allowed_plex_root)
    files_by_nfo = {}
    media_paths = []

    for episode in episodes:
        parts = episode_parts(episode)
        if not parts:
            raise ValueError(f"Episode {episode.get('ratingKey')} has no media file")
        for part_path in parts:
            plex_file = Path(part_path)
            try:
                plex_file.relative_to(allowed)
            except ValueError as exc:
                raise ValueError(
                    f"Episode is outside allowed Plex root {allowed}: {part_path}"
                ) from exc
            if plex_file.suffix.lower() not in VIDEO_SUFFIXES:
                raise ValueError(f"Unsupported media extension: {part_path}")
            local_file = map_media_path(
                part_path,
                plex_prefix=plex_prefix,
                filesystem_prefix=filesystem_prefix,
            )
            if not local_file.is_file():
                if missing_media is not None:
                    entry = {
                        "rating_key": str(episode.get("ratingKey")),
                        "season": episode.get("parentIndex"),
                        "episode": episode.get("index"),
                        "plex_path": part_path,
                        "local_path": str(local_file),
                        "reason": "Plex references a missing media file",
                    }
                    if entry not in missing_media:
                        missing_media.append(entry)
                continue
            nfo_path = local_file.with_suffix(".nfo")
            bucket = files_by_nfo.setdefault(nfo_path, [])
            episode_for_file = dict(episode)
            episode_for_file["_selected_part_file"] = part_path
            if not any(
                existing.get("ratingKey") == episode_for_file.get("ratingKey")
                for existing in bucket
            ):
                bucket.append(episode_for_file)
            media_paths.append(local_file)

    if not media_paths:
        raise ValueError("The selected show has no episode media")

    show_roots = show_locations(
        show,
        plex_prefix=plex_prefix,
        filesystem_prefix=filesystem_prefix,
        allowed_plex_root=allowed_plex_root,
    )
    for media_path in media_paths:
        if not any(
            media_path == show_root or show_root in media_path.parents
            for show_root in show_roots
        ):
            raise ValueError(
                f"Episode file is outside all Plex show locations {show_roots}: "
                f"{media_path}"
            )
    allowed_local = map_media_path(
        str(allowed) + os.sep,
        plex_prefix=plex_prefix,
        filesystem_prefix=filesystem_prefix,
    )
    for show_root in show_roots:
        try:
            show_root.relative_to(allowed_local)
        except ValueError as exc:
            raise ValueError(
                f"Show root is outside allowed filesystem root: {show_root}"
            ) from exc

    targets = [
        ExportTarget(
            kind="show",
            path=show_root / "tvshow.nfo",
            content=build_show_nfo(
                show,
                poster_url=poster_url,
                artwork_urls=artwork_urls,
            ),
        )
        for show_root in show_roots
    ]
    for nfo_path in sorted(files_by_nfo):
        grouped = sorted(
            files_by_nfo[nfo_path],
            key=lambda item: (item.get("parentIndex", 0), item.get("index", 0)),
        )
        targets.append(
            ExportTarget(
                kind="episode",
                path=nfo_path,
                content=build_episode_nfo(grouped),
            )
        )
    return show_roots, targets, media_paths


def build_movie_plan(
    movie,
    *,
    plex_prefix,
    filesystem_prefix,
    allowed_plex_root,
    artwork_urls=None,
    missing_media=None,
):
    allowed = Path(allowed_plex_root)
    files_by_nfo = {}
    media_paths = []
    for part_path in episode_parts(movie):
        plex_file = Path(part_path)
        try:
            plex_file.relative_to(allowed)
        except ValueError as exc:
            raise ValueError(
                f"Movie is outside allowed Plex root {allowed}: {part_path}"
            ) from exc
        if plex_file.suffix.lower() not in VIDEO_SUFFIXES:
            raise ValueError(f"Unsupported media extension: {part_path}")
        local_file = map_media_path(
            part_path,
            plex_prefix=plex_prefix,
            filesystem_prefix=filesystem_prefix,
        )
        if not local_file.is_file():
            if missing_media is not None:
                entry = {
                    "rating_key": str(movie.get("ratingKey")),
                    "plex_path": part_path,
                    "local_path": str(local_file),
                    "reason": "Plex references a missing media file",
                }
                if entry not in missing_media:
                    missing_media.append(entry)
            continue
        bucket = files_by_nfo.setdefault(local_file.with_suffix(".nfo"), [])
        if part_path not in bucket:
            bucket.append(part_path)
        media_paths.append(local_file)
    if not media_paths:
        raise ValueError(f"Movie {movie.get('ratingKey')} has no media file")

    allowed_local = map_media_path(
        str(allowed) + os.sep,
        plex_prefix=plex_prefix,
        filesystem_prefix=filesystem_prefix,
    )
    targets = []
    for nfo_path in sorted(files_by_nfo):
        try:
            nfo_path.relative_to(allowed_local)
        except ValueError as exc:
            raise ValueError(
                f"Movie NFO is outside allowed filesystem root: {nfo_path}"
            ) from exc
        part_paths = sorted(files_by_nfo[nfo_path])
        movie_for_file = dict(movie)
        movie_for_file["_artwork_stem"] = nfo_path.stem
        if len(part_paths) == 1:
            movie_for_file["_selected_part_file"] = part_paths[0]
        else:
            movie_for_file.pop("_selected_part_file", None)
            movie_for_file["_omit_stream_details"] = True
        targets.append(
            ExportTarget(
                kind="movie",
                path=nfo_path,
                content=build_movie_nfo(
                    movie_for_file,
                    artwork_urls=artwork_urls,
                ),
            )
        )
    return targets, media_paths


def metadata_summary(show, episodes):
    streams = {"video": 0, "audio": 0, "subtitle": 0}
    for episode in episodes:
        for media in episode.get("Media", []):
            for part in media.get("Part", []):
                for stream in part.get("Stream", []):
                    stream_type = int(stream.get("streamType") or 0)
                    if stream_type == 1:
                        streams["video"] += 1
                    elif stream_type == 2:
                        streams["audio"] += 1
                    elif stream_type == 3:
                        streams["subtitle"] += 1
    return {
        "show_crew_counts": {
            kind: len(show.get(kind, [])) for kind in CREW_TYPES if show.get(kind)
        },
        "show_actor_count": len(show.get("Role", [])),
        "show_rating_count": len(show.get("Rating", [])),
        "episode_actor_count": sum(len(item.get("Role", [])) for item in episodes),
        "episode_rating_count": sum(
            len(item.get("Rating", [])) for item in episodes
        ),
        "episode_user_rating_count": sum(
            item.get("userRating") is not None for item in episodes
        ),
        "episode_runtime_count": sum(
            runtime_minutes(item) is not None for item in episodes
        ),
        "portable_episode_thumb_count": sum(
            str(item.get("thumb") or "").startswith("https://")
            for item in episodes
        ),
        "internal_episode_thumb_count": sum(
            str(item.get("thumb") or "").startswith("/")
            for item in episodes
        ),
        "producer_count": sum(
            len(item.get("Producer", [])) for item in episodes
        ),
        "chapter_count": sum(len(item.get("Chapter", [])) for item in episodes),
        "stream_counts": streams,
    }


def movie_metadata_summary(movie):
    streams = {"video": 0, "audio": 0, "subtitle": 0}
    for media in movie.get("Media", []):
        for part in media.get("Part", []):
            for stream in part.get("Stream", []):
                stream_type = int(stream.get("streamType") or 0)
                if stream_type == 1:
                    streams["video"] += 1
                elif stream_type == 2:
                    streams["audio"] += 1
                elif stream_type == 3:
                    streams["subtitle"] += 1
    return {
        "crew_counts": {
            kind: len(movie.get(kind, [])) for kind in CREW_TYPES if movie.get(kind)
        },
        "actor_count": len(movie.get("Role", [])),
        "rating_count": len(movie.get("Rating", [])),
        "has_user_rating": movie.get("userRating") is not None,
        "has_runtime": runtime_minutes(movie) is not None,
        "portable_thumb_count": sum(
            str(image.get("url") or "").startswith("https://")
            for image in movie.get("Image", [])
        ),
        "producer_count": len(movie.get("Producer", [])),
        "chapter_count": len(movie.get("Chapter", [])),
        "stream_counts": streams,
    }


def source_file_manifest(media_paths):
    result = []
    for path in sorted(set(media_paths)):
        stat = path.stat()
        result.append(
            {
                "path": str(path),
                "size": stat.st_size,
                "mtime_ns": stat.st_mtime_ns,
            }
        )
    return result


def nfo_target_manifest(targets):
    return [
        {
            "kind": target.kind,
            "path": str(target.path),
            "sha256": hashlib.sha256(target.content).hexdigest(),
            "bytes": len(target.content),
        }
        for target in targets
    ]


def build_artwork_targets(images, nfo_targets):
    targets = {}
    image_suffixes = set(ARTWORK_EXTENSIONS.values()) | {".jpeg"}
    for nfo in nfo_targets:
        if nfo.kind not in {"show", "movie"}:
            continue
        prefix = f"{nfo.path.stem}-" if nfo.kind == "movie" else ""
        for image in images:
            path = nfo.path.with_name(prefix + image.filename)
            for candidate in path.parent.glob("*"):
                if (
                    candidate.stem == path.stem
                    and candidate != path
                    and candidate.suffix.lower() in image_suffixes
                    and candidate.is_file()
                ):
                    raise FileExistsError(
                        f"Artwork has an existing alternate extension: {candidate}"
                    )
            targets[path] = ExportTarget("artwork", path, image.content)
    return [targets[path] for path in sorted(targets)]


def atomic_write(path, content):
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
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.chmod(0o644)
        os.replace(temporary, path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def validate_targets(targets, *, overwrite):
    result = []
    for target in targets:
        if not target.path.exists():
            result.append({"path": str(target.path), "action": "create"})
            continue
        existing = target.path.read_bytes()
        if existing == target.content:
            result.append({"path": str(target.path), "action": "unchanged"})
        elif overwrite:
            result.append({"path": str(target.path), "action": "overwrite"})
        else:
            raise FileExistsError(
                f"Output already exists with different content: {target.path}"
            )
    return result


def write_targets(targets, actions, *, apply):
    for target, action in zip(targets, actions):
        if action["action"] == "unchanged":
            continue
        if apply:
            atomic_write(target.path, target.content)
            action["action"] = "written"
        else:
            action["action"] = "would-" + action["action"]


@dataclass(frozen=True)
class MatroskaTarget:
    path: Path
    title: str
    tags: bytes
    fansub_group: Optional[str]
    fansub_group_source: str
    existing_managed_tag: bool
    unchanged: bool


PLEX_TAG_MARKER = "PLEX_METADATA_SOURCE"


def add_matroska_simple(tag, name, value):
    if value is None:
        return
    text = clean_xml_text(value)
    if not text:
        return
    simple = ET.SubElement(tag, "Simple")
    add_text(simple, "Name", name)
    add_text(simple, "String", text)


def episode_snapshot(episode):
    return {
        "rating_key": episode.get("ratingKey"),
        "title": episode.get("title"),
        "original_title": episode.get("originalTitle"),
        "season": episode.get("parentIndex"),
        "episode": episode.get("index"),
        "plot": episode.get("summary"),
        "aired": episode.get("originallyAvailableAt"),
        "content_rating": episode.get("contentRating"),
        "runtime_minutes": runtime_minutes(episode),
        "user_rating": episode.get("userRating"),
        "ids": external_ids(episode),
        "ratings": [
            {
                "provider": rating_provider(rating),
                "value": rating.get("value"),
                "type": rating.get("type"),
            }
            for rating in episode.get("Rating", [])
        ],
        "directors": [
            director.get("tag") for director in episode.get("Director", [])
        ],
        "writers": [
            writer.get("tag") for writer in episode.get("Writer", [])
        ],
        "producers": [
            producer.get("tag") for producer in episode.get("Producer", [])
        ],
        "actors": [
            {
                "name": actor.get("tag"),
                "role": actor.get("role"),
                "thumb": actor.get("thumb"),
            }
            for actor in episode.get("Role", [])
        ],
        "chapters": [
            {
                "index": chapter.get("index"),
                "title": chapter.get("tag"),
                "start_time_offset": chapter.get("startTimeOffset"),
                "end_time_offset": chapter.get("endTimeOffset"),
            }
            for chapter in episode.get("Chapter", [])
        ],
    }


def build_managed_matroska_tag(
    show,
    episodes,
    show_nfo,
    episode_nfo,
    fansub_group=None,
):
    if isinstance(episodes, dict):
        episodes = [episodes]
    episodes = list(episodes)
    if not episodes:
        raise ValueError("At least one episode is required for a Matroska tag")
    tag = ET.Element("Tag")
    targets = ET.SubElement(tag, "Targets")
    add_text(targets, "TargetTypeValue", 50)
    add_text(targets, "TargetType", "EPISODE")
    add_matroska_simple(tag, PLEX_TAG_MARKER, "plex")
    add_matroska_simple(tag, "PLEX_METADATA_VERSION", 2)
    add_matroska_simple(tag, "PLEX_SHOW_RATING_KEY", show.get("ratingKey"))
    add_matroska_simple(tag, "PLEX_SHOW_ORDERING", show.get("showOrdering"))
    add_matroska_simple(tag, "SHOW_TITLE", show.get("title"))
    add_matroska_simple(tag, "FANSUB_GROUP", fansub_group)
    if crew_members(show):
        add_matroska_simple(
            tag,
            "PLEX_SHOW_CREW_JSON",
            json.dumps(crew_members(show), ensure_ascii=False, separators=(",", ":")),
        )
    if show.get("_metadata_supplements"):
        add_matroska_simple(
            tag,
            "PLEX_METADATA_SUPPLEMENTS_JSON",
            json.dumps(
                show["_metadata_supplements"],
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        )
    add_matroska_simple(tag, "EPISODE_COUNT", len(episodes))
    add_matroska_simple(
        tag,
        "PLEX_EPISODES_JSON",
        json.dumps(
            [episode_snapshot(episode) for episode in episodes],
            ensure_ascii=False,
            separators=(",", ":"),
        ),
    )
    for source, identifier in external_ids(show).items():
        add_matroska_simple(tag, f"SHOW_{source.upper()}_ID", identifier)
    for genre in show.get("Genre", []):
        add_matroska_simple(tag, "GENRE", genre.get("tag"))
    if len(episodes) == 1:
        episode = episodes[0]
        add_matroska_simple(
            tag,
            "PLEX_EPISODE_RATING_KEY",
            episode.get("ratingKey"),
        )
        add_matroska_simple(tag, "TITLE", episode.get("title"))
        add_matroska_simple(tag, "ORIGINAL_TITLE", episode.get("originalTitle"))
        add_matroska_simple(tag, "SEASON", episode.get("parentIndex"))
        add_matroska_simple(tag, "EPISODE", episode.get("index"))
        add_matroska_simple(tag, "SUMMARY", episode.get("summary"))
        add_matroska_simple(
            tag,
            "DATE_RELEASED",
            episode.get("originallyAvailableAt"),
        )
        add_matroska_simple(tag, "CONTENT_RATING", episode.get("contentRating"))
        add_matroska_simple(tag, "RUNTIME_MINUTES", runtime_minutes(episode))
        add_matroska_simple(tag, "PLEX_USER_RATING", episode.get("userRating"))
        for source, identifier in external_ids(episode).items():
            add_matroska_simple(tag, f"{source.upper()}_ID", identifier)
        for rating in episode.get("Rating", []):
            value = rating.get("value")
            if value is not None:
                add_matroska_simple(
                    tag,
                    f"RATING_{rating_provider(rating).upper()}",
                    value,
                )
        for director in episode.get("Director", []):
            add_matroska_simple(tag, "DIRECTOR", director.get("tag"))
        for writer in episode.get("Writer", []):
            add_matroska_simple(tag, "WRITTEN_BY", writer.get("tag"))
        for producer in episode.get("Producer", []):
            add_matroska_simple(tag, "PRODUCER", producer.get("tag"))
        for actor in episode.get("Role", []):
            name = actor.get("tag")
            role = actor.get("role")
            credit = name
            if name and role:
                credit = f"{name} ({role})"
            add_matroska_simple(tag, "ACTOR", credit)
        if episode.get("Chapter"):
            add_matroska_simple(
                tag,
                "PLEX_CHAPTERS_JSON",
                json.dumps(
                    episode_snapshot(episode)["chapters"],
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            )
    add_matroska_simple(tag, "PLEX_SHOW_NFO_XML", show_nfo.decode("utf-8"))
    add_matroska_simple(
        tag,
        "PLEX_EPISODE_NFO_XML",
        episode_nfo.decode("utf-8"),
    )
    return tag


def build_movie_matroska_tag(movie, movie_nfo, fansub_group=None):
    tag = ET.Element("Tag")
    targets = ET.SubElement(tag, "Targets")
    add_text(targets, "TargetTypeValue", 50)
    add_text(targets, "TargetType", "MOVIE")
    add_matroska_simple(tag, PLEX_TAG_MARKER, "plex")
    add_matroska_simple(tag, "PLEX_METADATA_VERSION", 2)
    add_matroska_simple(tag, "PLEX_MEDIA_KIND", "movie")
    add_matroska_simple(tag, "PLEX_MOVIE_RATING_KEY", movie.get("ratingKey"))
    add_matroska_simple(tag, "FANSUB_GROUP", fansub_group)
    add_matroska_simple(tag, "TITLE", movie.get("title"))
    add_matroska_simple(tag, "ORIGINAL_TITLE", movie.get("originalTitle"))
    add_matroska_simple(tag, "SUMMARY", movie.get("summary"))
    add_matroska_simple(tag, "DATE_RELEASED", movie.get("originallyAvailableAt"))
    add_matroska_simple(tag, "CONTENT_RATING", movie.get("contentRating"))
    add_matroska_simple(tag, "RUNTIME_MINUTES", runtime_minutes(movie))
    add_matroska_simple(tag, "PLEX_USER_RATING", movie.get("userRating"))
    if crew_members(movie):
        add_matroska_simple(
            tag,
            "PLEX_CREW_JSON",
            json.dumps(crew_members(movie), ensure_ascii=False, separators=(",", ":")),
        )
    if movie.get("_metadata_supplements"):
        add_matroska_simple(
            tag,
            "PLEX_METADATA_SUPPLEMENTS_JSON",
            json.dumps(
                movie["_metadata_supplements"],
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        )
    for source, identifier in external_ids(movie).items():
        add_matroska_simple(tag, f"{source.upper()}_ID", identifier)
    for rating in movie.get("Rating", []):
        value = rating.get("value")
        if value is not None:
            add_matroska_simple(
                tag,
                f"RATING_{rating_provider(rating).upper()}",
                value,
            )
    for genre in movie.get("Genre", []):
        add_matroska_simple(tag, "GENRE", genre.get("tag"))
    for director in movie.get("Director", []):
        add_matroska_simple(tag, "DIRECTOR", director.get("tag"))
    for writer in movie.get("Writer", []):
        add_matroska_simple(tag, "WRITTEN_BY", writer.get("tag"))
    for producer in movie.get("Producer", []):
        add_matroska_simple(tag, "PRODUCER", producer.get("tag"))
    for actor in movie.get("Role", []):
        name = actor.get("tag")
        role = actor.get("role")
        credit = name
        if name and role:
            credit = f"{name} ({role})"
        add_matroska_simple(tag, "ACTOR", credit)
    add_matroska_simple(tag, "PLEX_MOVIE_NFO_XML", movie_nfo.decode("utf-8"))
    return tag


def matroska_tag_signature(root):
    for tag in root.findall("Tag"):
        signature = []
        managed = False
        for simple in tag.findall("Simple"):
            name = simple.findtext("Name")
            value = simple.findtext("String")
            signature.append((name, value))
            if name == PLEX_TAG_MARKER:
                managed = True
        if managed:
            return tuple(signature)
    return None


def merge_matroska_tags(
    existing_content,
    show,
    episode,
    show_nfo,
    episode_nfo,
    fansub_group=None,
):
    if existing_content.strip():
        root = ET.fromstring(existing_content)
        if root.tag != "Tags":
            raise ValueError("Matroska tag XML root is not <Tags>")
    else:
        root = ET.Element("Tags")
    require_supplement_configuration(show, root)
    managed = []
    for tag in root.findall("Tag"):
        if not tag.findall("Simple"):
            managed.append(tag)
            continue
        for simple in tag.findall("Simple"):
            if simple.findtext("Name") == PLEX_TAG_MARKER:
                managed.append(tag)
                break
    for tag in managed:
        root.remove(tag)
    root.append(
        build_managed_matroska_tag(
            show,
            episode,
            show_nfo,
            episode_nfo,
            fansub_group=fansub_group,
        )
    )
    ET.indent(root, space="  ")
    return (
        XML_HEADER
        + ET.tostring(root, encoding="utf-8", short_empty_elements=True)
        + b"\n"
    )


def merge_movie_matroska_tags(
    existing_content,
    movie,
    movie_nfo,
    fansub_group=None,
):
    if existing_content.strip():
        root = ET.fromstring(existing_content)
        if root.tag != "Tags":
            raise ValueError("Matroska tag XML root is not <Tags>")
    else:
        root = ET.Element("Tags")
    require_supplement_configuration(movie, root)
    for existing_tag in list(root.findall("Tag")):
        if not existing_tag.findall("Simple") or any(
            simple.findtext("Name") == PLEX_TAG_MARKER
            for simple in existing_tag.findall("Simple")
        ):
            root.remove(existing_tag)
    root.append(
        build_movie_matroska_tag(
            movie,
            movie_nfo,
            fansub_group=fansub_group,
        )
    )
    ET.indent(root, space="  ")
    return (
        XML_HEADER
        + ET.tostring(root, encoding="utf-8", short_empty_elements=True)
        + b"\n"
    )


def extract_matroska_tags(path):
    with tempfile.TemporaryDirectory(prefix="plex-nfo-tags-") as directory:
        output = Path(directory) / "tags.xml"
        subprocess.run(
            ["mkvextract", str(path), "tags", str(output)],
            check=True,
            capture_output=True,
        )
        if not output.exists():
            return b"<Tags />\n"
        return output.read_bytes()


def mkvmerge_inspect(path):
    result = subprocess.run(
        ["mkvmerge", "-J", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def matroska_identity(inspection):
    return {
        "tracks": inspection.get("tracks", []),
        "attachments": inspection.get("attachments", []),
        "chapters": inspection.get("chapters", []),
    }


def matroska_title(inspection):
    return str(
        inspection.get("container", {}).get("properties", {}).get("title") or ""
    )


def stream_hash(path):
    result = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(path),
            "-map",
            "0:v?",
            "-map",
            "0:a?",
            "-map",
            "0:s?",
            "-c",
            "copy",
            "-f",
            "streamhash",
            "-hash",
            "sha256",
            "-",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip().splitlines()


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def attachment_hashes(path, inspection):
    hashes = []
    with tempfile.TemporaryDirectory(prefix="plex-nfo-attachments-") as directory:
        for index, attachment in enumerate(inspection.get("attachments", [])):
            destination = Path(directory) / str(index)
            subprocess.run(
                [
                    "mkvextract",
                    str(path),
                    "attachments",
                    f"{attachment['id']}:{destination}",
                ],
                check=True,
                capture_output=True,
            )
            hashes.append(
                {
                    "id": attachment["id"],
                    "file_name": attachment.get("file_name"),
                    "sha256": file_sha256(destination),
                }
            )
    return hashes


def chapter_hash(path, inspection):
    if not inspection.get("chapters"):
        return None
    with tempfile.TemporaryDirectory(prefix="plex-nfo-chapters-") as directory:
        output = Path(directory) / "chapters.xml"
        subprocess.run(
            ["mkvextract", str(path), "chapters", str(output)],
            check=True,
            capture_output=True,
        )
        return file_sha256(output)


def media_snapshot(path):
    inspection = mkvmerge_inspect(path)
    stat = path.stat()
    return {
        "identity": matroska_identity(inspection),
        "streams": stream_hash(path),
        "chapters": chapter_hash(path, inspection),
        "attachments": attachment_hashes(path, inspection),
        "mode": stat.st_mode & 0o7777,
        "uid": stat.st_uid,
        "gid": stat.st_gid,
    }


def read_existing_nfo(path, root_element):
    if not path.is_file():
        raise FileNotFoundError(f"Existing NFO is missing for embedding: {path}")
    content = path.read_bytes()
    if f"<{root_element}".encode() not in content:
        raise ValueError(f"Existing NFO does not contain <{root_element}>: {path}")
    return content


def read_existing_show_nfo(local_path, filesystem_prefix):
    root = Path(filesystem_prefix).resolve()
    current = local_path.parent.resolve()
    while True:
        candidate = current / "tvshow.nfo"
        if candidate.is_file():
            return read_existing_nfo(candidate, "tvshow")
        if current == root or root not in current.parents:
            break
        current = current.parent
    raise FileNotFoundError(
        f"Existing tvshow.nfo is missing for embedding: {local_path}"
    )


def managed_fansub_group(existing_content):
    if not existing_content.strip():
        return None
    root = ET.fromstring(existing_content)
    for tag in root.findall("Tag"):
        values = {
            simple.findtext("Name"): simple.findtext("String")
            for simple in tag.findall("Simple")
        }
        if values.get(PLEX_TAG_MARKER) != "plex":
            continue
        return values.get("FANSUB_GROUP") or values.get("SUBTITLE_GROUP")
    return None


def resolve_fansub_group(
    local_path,
    existing_content,
    explicit_group=None,
    prompt=False,
    directory_cache=None,
):
    if explicit_group:
        value = str(explicit_group).strip()
        return (value or None, "explicit")

    existing = managed_fansub_group(existing_content)
    if existing:
        return existing, "existing"

    cache = directory_cache if directory_cache is not None else {}
    directory = local_path.parent
    if directory not in cache:
        groups = set()
        for sibling in sorted(directory.glob("*.mkv")):
            if sibling == local_path:
                continue
            try:
                group = managed_fansub_group(extract_matroska_tags(sibling))
            except subprocess.CalledProcessError:
                continue
            if group:
                groups.add(group)
        cache[directory] = groups
    groups = cache[directory]
    if len(groups) == 1:
        return next(iter(groups)), "neighbor"
    if prompt and sys.stdin.isatty():
        prompt_text = f"Fansub/subtitle group for {directory}"
        if groups:
            prompt_text += f" (neighbors disagree: {', '.join(sorted(groups))})"
        value = input(f"{prompt_text} (Enter to leave unset): ").strip()
        if value:
            cache[directory] = {value}
            return value, "prompt"
    return None, "ambiguous" if len(groups) > 1 else "unset"


def plan_matroska_targets(
    show,
    episodes,
    *,
    plex_prefix,
    filesystem_prefix,
    artwork_urls,
    missing_media=None,
    embed_existing_nfo=False,
    fansub_group=None,
    prompt_fansub_group=False,
):
    targets = []
    unsupported = []
    fansub_cache = {}
    episodes_by_path = {}
    unsupported_by_path = {}
    for episode in episodes:
        for part_path in episode_parts(episode):
            local_path = map_media_path(
                part_path,
                plex_prefix=plex_prefix,
                filesystem_prefix=filesystem_prefix,
            )
            if not local_path.is_file():
                if missing_media is not None:
                    entry = {
                        "rating_key": str(episode.get("ratingKey")),
                        "season": episode.get("parentIndex"),
                        "episode": episode.get("index"),
                        "plex_path": part_path,
                        "local_path": str(local_path),
                        "reason": "Plex references a missing media file",
                    }
                    if entry not in missing_media:
                        missing_media.append(entry)
                continue
            if local_path.suffix.lower() != ".mkv":
                unsupported_by_path.setdefault(
                    local_path,
                    {
                        "path": str(local_path),
                        "extension": local_path.suffix.lower(),
                        "reason": "metadata embedding is currently Matroska-only",
                    },
                )
                continue
            episode_for_file = dict(episode)
            episode_for_file["_selected_part_file"] = part_path
            bucket = episodes_by_path.setdefault(local_path, [])
            if not any(
                existing.get("ratingKey") == episode_for_file.get("ratingKey")
                for existing in bucket
            ):
                bucket.append(episode_for_file)
    unsupported.extend(unsupported_by_path.values())
    for local_path, grouped in sorted(episodes_by_path.items()):
        grouped = sorted(
            grouped,
            key=lambda item: (item.get("parentIndex", 0), item.get("index", 0)),
        )
        if embed_existing_nfo:
            show_nfo = read_existing_show_nfo(local_path, filesystem_prefix)
            episode_nfo = read_existing_nfo(
                local_path.with_suffix(".nfo"),
                "episodedetails",
            )
        else:
            show_nfo = build_show_nfo(show, artwork_urls=artwork_urls)
            episode_nfo = build_episode_nfo(grouped)
        existing = extract_matroska_tags(local_path)
        resolved_group, group_source = resolve_fansub_group(
            local_path=local_path,
            existing_content=existing,
            explicit_group=fansub_group,
            prompt=prompt_fansub_group,
            directory_cache=fansub_cache,
        )
        desired = merge_matroska_tags(
            existing,
            show,
            grouped,
            show_nfo,
            episode_nfo,
            fansub_group=resolved_group,
        )
        existing_signature = matroska_tag_signature(ET.fromstring(existing))
        desired_signature = matroska_tag_signature(ET.fromstring(desired))
        title = str(grouped[0].get("title") or "") if len(grouped) == 1 else ""
        current_title = matroska_title(mkvmerge_inspect(local_path))
        title_unchanged = not title or current_title == title
        targets.append(
            MatroskaTarget(
                path=local_path,
                title=title,
                tags=desired,
                fansub_group=resolved_group,
                fansub_group_source=group_source,
                existing_managed_tag=existing_signature is not None,
                unchanged=(
                    existing_signature == desired_signature
                    and title_unchanged
                ),
            )
        )
    return targets, unsupported


def plan_movie_matroska_targets(
    movie,
    *,
    plex_prefix,
    filesystem_prefix,
    artwork_urls,
    missing_media=None,
    embed_existing_nfo=False,
    fansub_group=None,
    prompt_fansub_group=False,
):
    targets = []
    unsupported = []
    fansub_cache = {}
    for part_path in episode_parts(movie):
        local_path = map_media_path(
            part_path,
            plex_prefix=plex_prefix,
            filesystem_prefix=filesystem_prefix,
        )
        if not local_path.is_file():
            if missing_media is not None:
                entry = {
                    "rating_key": str(movie.get("ratingKey")),
                    "plex_path": part_path,
                    "local_path": str(local_path),
                    "reason": "Plex references a missing media file",
                }
                if entry not in missing_media:
                    missing_media.append(entry)
            continue
        if local_path.suffix.lower() != ".mkv":
            unsupported.append(
                {
                    "path": str(local_path),
                    "extension": local_path.suffix.lower(),
                    "reason": "metadata embedding is currently Matroska-only",
                }
            )
            continue
        movie_for_file = dict(movie)
        movie_for_file["_selected_part_file"] = part_path
        movie_nfo = (
            read_existing_nfo(local_path.with_suffix(".nfo"), "movie")
            if embed_existing_nfo
            else build_movie_nfo(movie_for_file, artwork_urls=artwork_urls)
        )
        existing = extract_matroska_tags(local_path)
        resolved_group, group_source = resolve_fansub_group(
            local_path=local_path,
            existing_content=existing,
            explicit_group=fansub_group,
            prompt=prompt_fansub_group,
            directory_cache=fansub_cache,
        )
        desired = merge_movie_matroska_tags(
            existing,
            movie_for_file,
            movie_nfo,
            fansub_group=resolved_group,
        )
        existing_signature = matroska_tag_signature(ET.fromstring(existing))
        desired_signature = matroska_tag_signature(ET.fromstring(desired))
        title = str(movie.get("title") or "")
        current_title = matroska_title(mkvmerge_inspect(local_path))
        targets.append(
            MatroskaTarget(
                path=local_path,
                title=title,
                tags=desired,
                fansub_group=resolved_group,
                fansub_group_source=group_source,
                existing_managed_tag=existing_signature is not None,
                unchanged=(
                    existing_signature == desired_signature
                    and current_title == title
                ),
            )
        )
    return targets, unsupported


def validate_matroska_targets(targets, *, overwrite):
    actions = []
    for target in targets:
        if target.unchanged:
            action = "unchanged"
        elif target.existing_managed_tag and not overwrite:
            raise FileExistsError(
                "Matroska metadata already contains a different managed "
                f"Plex tag: {target.path}"
            )
        elif target.existing_managed_tag:
            action = "overwrite"
        else:
            action = "embed"
        actions.append({
            "path": str(target.path),
            "action": action,
            "fansub_group": target.fansub_group,
            "fansub_group_source": target.fansub_group_source,
        })
    return actions


def verify_matroska_target(target, before):
    inspection = mkvmerge_inspect(target.path)
    after = media_snapshot(target.path)
    if after["identity"] != before["identity"]:
        raise RuntimeError(f"Matroska track layout changed: {target.path}")
    if after["streams"] != before["streams"]:
        raise RuntimeError(f"Encoded stream payload changed: {target.path}")
    if after["chapters"] != before["chapters"]:
        raise RuntimeError(f"Matroska chapters changed: {target.path}")
    if after["attachments"] != before["attachments"]:
        raise RuntimeError(f"Matroska attachments changed: {target.path}")
    for field in ("mode", "uid", "gid"):
        if after[field] != before[field]:
            raise RuntimeError(
                f"Matroska file {field} changed unexpectedly: {target.path}"
            )
    if target.title and matroska_title(inspection) != target.title:
        raise RuntimeError(f"Matroska title verification failed: {target.path}")
    current_tags = ET.fromstring(extract_matroska_tags(target.path))
    desired_tags = ET.fromstring(target.tags)
    if matroska_tag_signature(current_tags) != matroska_tag_signature(
        desired_tags
    ):
        raise RuntimeError(f"Matroska Plex tag verification failed: {target.path}")


def apply_matroska_target(target):
    with tempfile.TemporaryDirectory(prefix="plex-nfo-apply-") as directory:
        tag_path = Path(directory) / "tags.xml"
        tag_path.write_bytes(target.tags)
        command = ["mkvpropedit", str(target.path)]
        if target.title:
            command.extend(
                [
                    "--edit",
                    "info",
                    "--set",
                    f"title={target.title}",
                ]
            )
        command.extend(["--tags", f"all:{tag_path}"])
        subprocess.run(command, check=True, capture_output=True)


def write_matroska_targets(targets, actions, *, apply, workers):
    changed = [
        (target, action)
        for target, action in zip(targets, actions)
        if action["action"] != "unchanged"
    ]
    if not apply:
        for _target, action in changed:
            action["action"] = "would-" + action["action"]
        return
    if not changed:
        return
    with ThreadPoolExecutor(max_workers=workers) as executor:
        snapshots = list(
            executor.map(
                lambda target_action: media_snapshot(target_action[0].path),
                changed,
            )
        )
    for (target, action), before in zip(changed, snapshots):
        apply_matroska_target(target)
        verify_matroska_target(target, before)
        action["action"] = "embedded"
        action["stream_hash_verified"] = True


def fetch_public_image(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.netloc or not parts.hostname:
        raise ValueError(f"Artwork candidate is not an absolute HTTPS URL: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        content = response.read(MAX_ARTWORK_BYTES + 1)
    if len(content) > MAX_ARTWORK_BYTES:
        raise ValueError("Artwork exceeds the 25 MB download limit")
    return content


def fetch_public_text(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.netloc or not parts.hostname:
        raise ValueError(f"Artwork page is not an absolute HTTPS URL: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", errors="replace")


def difference_hash(image):
    pixels = image.tobytes()
    result = 0
    for row in range(8):
        for column in range(8):
            result = (result << 1) | int(
                pixels[row * 9 + column] > pixels[row * 9 + column + 1]
            )
    return result


def image_features(content):
    image = Image.open(io.BytesIO(content)).convert("RGBA")
    alpha_channel = image.getchannel("A")
    composites = []
    for background in ((255, 255, 255, 255), (0, 0, 0, 255)):
        canvas = Image.new("RGBA", image.size, background)
        canvas.alpha_composite(image)
        normalized = canvas.convert("RGB").resize(
            (32, 32),
            Image.Resampling.LANCZOS,
        )
        gray = normalized.convert("L").resize(
            (9, 8),
            Image.Resampling.LANCZOS,
        )
        composites.append((normalized.tobytes(), difference_hash(gray)))
    normalized_alpha = alpha_channel.resize(
        (32, 32),
        Image.Resampling.LANCZOS,
    )
    alpha_gray = normalized_alpha.resize(
        (9, 8),
        Image.Resampling.LANCZOS,
    )
    return {
        "composites": composites,
        "alpha": (normalized_alpha.tobytes(), difference_hash(alpha_gray)),
        "has_transparency": alpha_channel.getextrema()[0] < 255,
        "size": image.size,
    }


def image_byte_distance(left, right):
    return sum(abs(first - second) for first, second in zip(left, right)) / len(left)


def image_feature_distance(selected, candidate):
    selected_composites = selected["composites"]
    candidate_composites = candidate["composites"]
    mean_distance = min(
        image_byte_distance(selected_pixels, candidate_pixels)
        for (selected_pixels, _), (candidate_pixels, _) in zip(
            selected_composites,
            candidate_composites,
        )
    )
    hash_distance = min(
        (selected_hash ^ candidate_hash).bit_count()
        for (_, selected_hash), (_, candidate_hash) in zip(
            selected_composites,
            candidate_composites,
        )
    )
    alpha_mean_distance = image_byte_distance(
        selected["alpha"][0],
        candidate["alpha"][0],
    )
    alpha_hash_distance = (selected["alpha"][1] ^ candidate["alpha"][1]).bit_count()
    return (
        mean_distance,
        hash_distance,
        alpha_mean_distance,
        alpha_hash_distance,
        selected["has_transparency"] or candidate["has_transparency"],
    )


def resolve_artwork_url(
    selected_image,
    candidates,
    *,
    artwork_kind,
    workers=4,
    fetcher=None,
):
    if not selected_image:
        return None
    if workers < 1:
        raise ValueError("Artwork worker count must be positive")
    selected_features = image_features(selected_image)
    selected_size = selected_features["size"]
    fetch = fetcher or fetch_public_image
    candidates_by_url = {}
    for item in candidates:
        url = item.get("key")
        if not isinstance(url, str) or urllib.parse.urlsplit(url).scheme != "https":
            continue
        provider = str(item.get("provider") or "").lower()
        thumb = item.get("thumb")
        comparison_url = url
        if (
            isinstance(thumb, str)
            and urllib.parse.urlsplit(thumb).scheme == "https"
        ):
            comparison_url = thumb
        current = candidates_by_url.get(url)
        if current is None:
            candidates_by_url[url] = {
                "provider": provider,
                "comparison_url": comparison_url,
            }
    urls = sorted(candidates_by_url)

    def compare(url):
        content = fetch(candidates_by_url[url]["comparison_url"])
        candidate_features = image_features(content)
        (
            mean_distance,
            hash_distance,
            alpha_mean_distance,
            alpha_hash_distance,
            has_transparency,
        ) = image_feature_distance(
            selected_features,
            candidate_features,
        )
        return {
            "url": url,
            "provider": candidates_by_url[url]["provider"],
            "mean_abs_difference": mean_distance,
            "dhash_distance": hash_distance,
            "alpha_mean_abs_difference": alpha_mean_distance,
            "alpha_dhash_distance": alpha_hash_distance,
            "has_transparency": has_transparency,
            "size": candidate_features["size"],
        }

    matches = []
    failures = []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [(url, executor.submit(compare, url)) for url in urls]
        for url, future in futures:
            try:
                matches.append(future.result(timeout=45))
            except (OSError, TimeoutError, ValueError, UnidentifiedImageError) as exc:
                failures.append((url, str(exc)))
    matches.sort(key=lambda item: (item["dhash_distance"], item["mean_abs_difference"]))
    if not matches:
        raise ArtworkResolutionError(
            f"No public Plex {artwork_kind} candidates could be read "
            f"({len(failures)} failed)"
        )
    selected_ratio = selected_size[0] / selected_size[1]
    matched = [
        item
        for item in matches
        if item["dhash_distance"] <= ARTWORK_MATCH_MAX_DHASH
        and item["mean_abs_difference"] <= ARTWORK_MATCH_MAX_MEAN_DIFFERENCE
        and (
            not item["has_transparency"]
            or (
                item["alpha_dhash_distance"] <= ARTWORK_MATCH_MAX_DHASH
                and item["alpha_mean_abs_difference"]
                <= ARTWORK_MATCH_MAX_MEAN_DIFFERENCE
            )
        )
        and abs(selected_ratio - item["size"][0] / item["size"][1])
        <= ARTWORK_MATCH_MAX_ASPECT_DELTA
    ]
    if not matched:
        raise ArtworkResolutionError(
            f"No public {artwork_kind} candidate visually matches "
            "Plex's selected artwork"
        )
    best = min(
        matched,
        key=lambda item: (
            item["dhash_distance"],
            item["mean_abs_difference"],
            ARTWORK_PROVIDER_PRIORITY.get(item["provider"], 10),
            -item["size"][0] * item["size"][1],
        ),
    )
    return best["url"]


def resolve_poster_url(selected_poster, candidates, *, workers=4, fetcher=None):
    return resolve_artwork_url(
        selected_poster,
        candidates,
        artwork_kind="poster",
        workers=workers,
        fetcher=fetcher,
    )


def tvdb_order_path(show):
    ordering = str(show.get("showOrdering") or "tvdbAired")
    paths = {
        "tvdbAired": "official",
        "tvdbDvd": "dvd",
        "tvdbAbsolute": "absolute",
    }
    if ordering not in paths:
        raise ArtworkResolutionError(
            f"Unsupported Plex TVDB ordering for season artwork: {ordering}"
        )
    return paths[ordering]


def resolve_media_directories(values, filesystem_prefix):
    root = Path(filesystem_prefix).resolve()
    selected = set()
    for value in values or []:
        path = Path(value)
        if not path.is_absolute():
            path = root / path
        path = path.resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise ValueError(
                f"Selected media directory is outside {root}: {value}"
            ) from exc
        if not path.is_dir():
            raise ValueError(f"Selected media directory does not exist: {path}")
        selected.add(path)
    return selected


def filter_episodes_by_media_directories(
    episodes,
    selected_directories,
    *,
    plex_prefix,
    filesystem_prefix,
):
    if not selected_directories:
        return episodes
    selected = []
    for episode in episodes:
        for part_path in episode_parts(episode):
            local_path = map_media_path(
                part_path,
                plex_prefix=plex_prefix,
                filesystem_prefix=filesystem_prefix,
            )
            if local_path.resolve().parent in selected_directories:
                selected.append(episode)
                break
    if not selected:
        raise ValueError("Selected media directories contain no Plex episodes")
    return selected


def extract_tvdb_season_posters(page, season_id):
    urls = re.findall(
        r"https://artworks\.thetvdb\.com/[^\s\"'<>]+",
        page,
    )
    marker = f"/season/{season_id}/posters/"
    return sorted({html.unescape(url) for url in urls if marker in url})


def resolve_tvdb_season_poster(
    show,
    season,
    selected_image,
    *,
    workers=4,
    page_fetcher=None,
    image_fetcher=None,
):
    slug = show.get("slug")
    season_index = season.get("index")
    season_id = external_ids(season).get("tvdb")
    if not slug or season_index is None or not season_id:
        raise ArtworkResolutionError(
            "TVDB season artwork lookup lacks the show slug, season index, or ID"
        )
    path = tvdb_order_path(show)
    page_url = (
        "https://thetvdb.com/series/"
        f"{urllib.parse.quote(str(slug), safe='')}/seasons/"
        f"{path}/{season_index}"
    )
    page_fetch = page_fetcher or fetch_public_text
    try:
        page = page_fetch(page_url)
    except (OSError, ValueError) as exc:
        raise ArtworkResolutionError(
            f"Could not read TVDB season artwork page {page_url}: {exc}"
        ) from exc
    candidates = [
        {"key": url, "provider": "tvdb"}
        for url in extract_tvdb_season_posters(page, season_id)
    ]
    if not candidates:
        raise ArtworkResolutionError(f"No TVDB poster URLs found on {page_url}")
    return resolve_artwork_url(
        selected_image,
        candidates,
        artwork_kind=f"season {season_index} poster",
        workers=workers,
        fetcher=image_fetcher,
    )


def resolve_collected_artwork(
    item,
    payload,
    *,
    workers=4,
    image_fetcher=None,
    page_fetcher=None,
):
    resolved = {}
    unresolved = []
    scope = "series" if payload.get("item_type", "show") == "show" else "movie"
    for kind, collected in payload.get("artwork", {}).items():
        selected_image = base64.b64decode(collected.get("selected_base64") or "")
        if not selected_image:
            if collected.get("source"):
                unresolved.append(
                    {
                        "scope": scope,
                        "kind": kind,
                        "reason": (
                            "Plex's selected artwork reference is unavailable"
                        ),
                    }
                )
            continue
        try:
            url = resolve_artwork_url(
                selected_image,
                collected.get("candidates", []),
                artwork_kind=kind,
                workers=workers,
                fetcher=image_fetcher,
            )
        except ArtworkResolutionError as exc:
            unresolved.append({"scope": scope, "kind": kind, "reason": str(exc)})
            continue
        if url:
            resolved[kind] = url

    season_posters = {}
    for collected in payload.get("seasons", []):
        season = collected.get("metadata", {})
        selected_image = base64.b64decode(collected.get("selected_base64") or "")
        if not selected_image:
            if collected.get("metadata", {}).get("thumb"):
                unresolved.append(
                    {
                        "scope": "season",
                        "season": season.get("index"),
                        "kind": "poster",
                        "reason": (
                            "Plex's selected season artwork reference is "
                            "unavailable"
                        ),
                    }
                )
            continue
        season_index = season.get("index")
        direct_error = None
        try:
            url = resolve_artwork_url(
                selected_image,
                collected.get("candidates", []),
                artwork_kind=f"season {season_index} poster",
                workers=workers,
                fetcher=image_fetcher,
            )
        except ArtworkResolutionError as exc:
            direct_error = str(exc)
            try:
                url = resolve_tvdb_season_poster(
                    item,
                    season,
                    selected_image,
                    workers=workers,
                    page_fetcher=page_fetcher,
                    image_fetcher=image_fetcher,
                )
            except ArtworkResolutionError as provider_error:
                unresolved.append(
                    {
                        "scope": "season",
                        "season": season_index,
                        "kind": "poster",
                        "reason": (f"{direct_error}; TVDB fallback: {provider_error}"),
                    }
                )
                continue
        if url and season_index is not None:
            season_posters[int(season_index)] = url
    if season_posters:
        resolved["season_posters"] = season_posters
    return resolved, unresolved


def artwork_image(stem, content, source):
    if len(content) > MAX_ARTWORK_BYTES:
        raise ValueError(f"Artwork {stem} exceeds the 25 MB limit")
    with Image.open(io.BytesIO(content)) as image:
        extension = ARTWORK_EXTENSIONS.get(image.format)
        if extension is None:
            raise ValueError(f"Unsupported artwork format for {stem}: {image.format}")
        width, height = image.size
        image.verify()
    return ArtworkImage(stem + extension, content, source, width, height)


def collect_local_artwork(payload, artwork_urls, *, image_fetcher):
    images = []
    for kind in ARTWORK_KINDS:
        selected = payload.get("artwork", {}).get(kind, {})
        url = artwork_urls.get(kind)
        content = base64.b64decode(selected.get("selected_base64") or "", validate=True)
        if not content and not url:
            continue
        image = artwork_image(
            kind,
            image_fetcher(url) if url else content,
            url or "plex-selected",
        )
        images.append(image)
        if not url:
            artwork_urls[kind] = image.filename
    season_urls = dict(artwork_urls.get("season_posters", {}))
    for selected in payload.get("seasons", []):
        season = selected["metadata"].get("index")
        content = base64.b64decode(selected.get("selected_base64") or "", validate=True)
        url = season_urls.get(season)
        if not content and not url:
            continue
        if not isinstance(season, int) or season < 0:
            raise ValueError("Selected season artwork requires a nonnegative season")
        stem = "season-specials-poster" if season == 0 else f"season{season:02d}-poster"
        image = artwork_image(
            stem,
            image_fetcher(url) if url else content,
            url or "plex-selected",
        )
        images.append(image)
        if not url:
            season_urls[season] = image.filename
    if season_urls:
        artwork_urls["season_posters"] = season_urls
    return images


def fetch_item(
    rating_key,
    *,
    item_type,
    ctid,
    preferences,
    plex_url,
    artwork_workers,
    episode_workers,
    local_artwork=False,
    supplements=None,
):
    result = None
    for attempt in range(3):
        result = subprocess.run(
            [
                "pct",
                "exec",
                str(ctid),
                "--",
                "python3",
                "-",
                rating_key,
                preferences,
                plex_url,
                str(episode_workers),
                item_type,
            ],
            input=textwrap.dedent(COLLECT_PLEX_SCRIPT).encode(),
            check=False,
            capture_output=True,
        )
        if result.returncode == 0:
            break
        if attempt < 2:
            time.sleep(attempt + 1)
    if result is None or result.returncode != 0:
        stderr = (
            (result.stderr if result else b"")
            .decode(
                "utf-8",
                errors="replace",
            )
            .strip()
        )
        stdout = (
            (result.stdout if result else b"")
            .decode(
                "utf-8",
                errors="replace",
            )
            .strip()
        )
        detail = stderr or stdout or "no collector output"
        raise RuntimeError(
            f"Plex {item_type} collection failed for {rating_key}: {detail}"
        )
    payload = json.loads(result.stdout)
    image_fetcher = lru_cache(maxsize=256)(fetch_public_image)
    artwork_urls, unresolved_artwork = resolve_collected_artwork(
        payload["item"],
        payload,
        workers=artwork_workers,
        image_fetcher=image_fetcher,
    )
    item, artwork_urls = apply_metadata_supplements(
        payload["item"],
        artwork_urls,
        item_type=item_type,
        supplements=load_supplements(supplements),
        selected_artwork=payload.get("artwork", {}),
    )
    images = (
        collect_local_artwork(payload, artwork_urls, image_fetcher=image_fetcher)
        if local_artwork
        else []
    )
    local_files = {Path(image.filename).stem: image.filename for image in images}
    for entry in unresolved_artwork:
        stem = entry["kind"]
        if entry["scope"] == "season":
            season = entry.get("season")
            if not isinstance(season, int):
                continue
            stem = (
                "season-specials-poster"
                if season == 0
                else f"season{int(season):02d}-poster"
            )
        if stem in local_files:
            entry["local_file"] = local_files[stem]
    return (
        item,
        payload["episodes"],
        artwork_urls,
        unresolved_artwork,
        images,
    )


def fetch_show(
    rating_key,
    **kwargs,
):
    return fetch_item(rating_key, item_type="show", **kwargs)


def fetch_movie(
    rating_key,
    **kwargs,
):
    movie, _episodes, artwork_urls, unresolved_artwork, images = fetch_item(
        rating_key,
        item_type="movie",
        **kwargs,
    )
    return movie, artwork_urls, unresolved_artwork, images


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plex-url", default="http://127.0.0.1:32400")
    parser.add_argument(
        "--preferences",
        default=(
            "/docker/plex-video/data/plex/"
            "Library/Application Support/Plex Media Server/Preferences.xml"
        ),
    )
    parser.add_argument("--pct-ctid", type=int, default=108)
    item_group = parser.add_mutually_exclusive_group(required=True)
    item_group.add_argument("--show-rating-key")
    item_group.add_argument("--movie-rating-key")
    parser.add_argument("--allowed-plex-root", required=True)
    parser.add_argument("--plex-prefix", default="/media/videos")
    parser.add_argument("--filesystem-prefix", default="/tank/media/videos")
    parser.add_argument("--episode-workers", type=int, default=4)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--embed-matroska", action="store_true")
    parser.add_argument("--embed-existing-nfo", action="store_true")
    parser.add_argument("--fansub-group")
    parser.add_argument("--media-directory", action="append")
    parser.add_argument("--prompt-fansub-group", action="store_true")
    parser.add_argument("--embed-workers", type=int, default=2)
    parser.add_argument("--local-artwork", action="store_true")
    parser.add_argument("--overwrite-artwork", action="store_true")
    parser.add_argument("--supplements", type=Path)
    parser.add_argument(
        "--artwork-workers",
        "--poster-workers",
        dest="artwork_workers",
        type=int,
        default=4,
    )
    args = parser.parse_args()
    if args.overwrite_artwork and not args.local_artwork:
        parser.error("--overwrite-artwork requires --local-artwork")
    if args.embed_existing_nfo and not args.embed_matroska:
        parser.error("--embed-existing-nfo requires --embed-matroska")
    if args.embed_existing_nfo and (args.local_artwork or args.overwrite_artwork):
        parser.error("--embed-existing-nfo does not permit artwork writes")
    if (args.fansub_group or args.prompt_fansub_group) and not args.embed_matroska:
        parser.error("--fansub-group options require --embed-matroska")
    if args.media_directory and not args.embed_matroska:
        parser.error("--media-directory requires --embed-matroska")
    return args


def main():
    args = parse_args()
    missing_media = []
    selected_directories = resolve_media_directories(
        args.media_directory,
        args.filesystem_prefix,
    )
    if args.show_rating_key:
        item_type = "show"
        item, episodes, artwork_urls, unresolved_artwork, images = fetch_show(
            rating_key=args.show_rating_key,
            ctid=args.pct_ctid,
            preferences=args.preferences,
            plex_url=args.plex_url,
            artwork_workers=args.artwork_workers,
            episode_workers=args.episode_workers,
            local_artwork=args.local_artwork,
            supplements=args.supplements,
        )
        episodes = filter_episodes_by_media_directories(
            episodes,
            selected_directories,
            plex_prefix=args.plex_prefix,
            filesystem_prefix=args.filesystem_prefix,
        )
        show_roots, targets, media_paths = build_plan(
            item,
            episodes,
            plex_prefix=args.plex_prefix,
            filesystem_prefix=args.filesystem_prefix,
            allowed_plex_root=args.allowed_plex_root,
            artwork_urls=artwork_urls,
            missing_media=missing_media,
        )
    else:
        item_type = "movie"
        item, artwork_urls, unresolved_artwork, images = fetch_movie(
            rating_key=args.movie_rating_key,
            ctid=args.pct_ctid,
            preferences=args.preferences,
            plex_url=args.plex_url,
            artwork_workers=args.artwork_workers,
            episode_workers=args.episode_workers,
            local_artwork=args.local_artwork,
            supplements=args.supplements,
        )
        episodes = []
        show_roots = []
        targets, media_paths = build_movie_plan(
            item,
            plex_prefix=args.plex_prefix,
            filesystem_prefix=args.filesystem_prefix,
            allowed_plex_root=args.allowed_plex_root,
            artwork_urls=artwork_urls,
            missing_media=missing_media,
        )
    if not item.get("_supplement_fingerprint"):
        for target in targets:
            if target.kind in {"show", "movie"} and target.path.is_file():
                existing = target.path.read_bytes()
                if b"<metadata_sources" in existing:
                    require_supplement_configuration(item, ET.fromstring(existing))
    if args.embed_existing_nfo:
        targets = [
            ExportTarget(
                kind=target.kind,
                path=target.path,
                content=read_existing_nfo(
                    target.path,
                    {
                        "show": "tvshow",
                        "episode": "episodedetails",
                        "movie": "movie",
                    }[target.kind],
                ),
            )
            for target in targets
        ]
    actions = validate_targets(targets, overwrite=args.overwrite)
    artwork_targets = build_artwork_targets(images, targets)
    artwork_actions = validate_targets(
        artwork_targets, overwrite=args.overwrite_artwork
    )
    matroska_targets = []
    matroska_actions = []
    unsupported_matroska = []
    if args.embed_matroska:
        if item_type == "show":
            matroska_targets, unsupported_matroska = plan_matroska_targets(
                item,
                episodes,
                plex_prefix=args.plex_prefix,
                filesystem_prefix=args.filesystem_prefix,
                artwork_urls=artwork_urls,
                missing_media=missing_media,
                embed_existing_nfo=args.embed_existing_nfo,
                fansub_group=args.fansub_group,
                prompt_fansub_group=args.prompt_fansub_group,
            )
        else:
            matroska_targets, unsupported_matroska = plan_movie_matroska_targets(
                item,
                plex_prefix=args.plex_prefix,
                filesystem_prefix=args.filesystem_prefix,
                artwork_urls=artwork_urls,
                missing_media=missing_media,
                embed_existing_nfo=args.embed_existing_nfo,
                fansub_group=args.fansub_group,
                prompt_fansub_group=args.prompt_fansub_group,
            )
        matroska_actions = validate_matroska_targets(
            matroska_targets,
            overwrite=args.overwrite,
        )
    write_targets(artwork_targets, artwork_actions, apply=args.apply)
    write_matroska_targets(
        matroska_targets,
        matroska_actions,
        apply=args.apply,
        workers=args.embed_workers,
    )
    write_targets(targets, actions, apply=args.apply)
    if args.apply:
        audited = validate_targets(artwork_targets, overwrite=False)
        if any(action["action"] != "unchanged" for action in audited):
            raise ValueError("Local artwork is missing after apply")
        for action in artwork_actions:
            action["hash_verified"] = True
    season_counts = {}
    for episode in episodes:
        season = int(episode.get("parentIndex", 0))
        season_counts[season] = season_counts.get(season, 0) + 1
    report = {
        "export_format_version": EXPORT_FORMAT_VERSION,
        "media_type": item_type,
        "title": item.get("title"),
        "show": item.get("title") if item_type == "show" else None,
        "rating_key": str(item.get("ratingKey")),
        "plex_show_ordering": (
            item.get("showOrdering") if item_type == "show" else None
        ),
        "original_title": item.get("originalTitle"),
        "external_ids": external_ids(item),
        "show_roots": [str(path) for path in show_roots],
        "show_root": str(show_roots[0]) if len(show_roots) == 1 else None,
        "season_counts": {
            f"S{season:02d}": season_counts[season] for season in sorted(season_counts)
        },
        "episodes": len(episodes),
        "media_files": len(set(media_paths)),
        "nfo_targets": len(targets),
        "metadata": (
            metadata_summary(item, episodes)
            if item_type == "show"
            else movie_metadata_summary(item)
        ),
        "artwork_urls": artwork_urls,
        "local_artwork": args.local_artwork,
        "artwork_targets": nfo_target_manifest(artwork_targets),
        "artwork_actions": artwork_actions,
        "artwork_images": [
            {
                "filename": image.filename,
                "source": image.source,
                "width": image.width,
                "height": image.height,
                "bytes": len(image.content),
                "sha256": hashlib.sha256(image.content).hexdigest(),
            }
            for image in images
        ],
        "metadata_supplements": item.get("_metadata_supplements", []),
        "supplement_fingerprint": item.get("_supplement_fingerprint"),
        "unresolved_artwork": unresolved_artwork,
        "output_targets": len(targets) + len(artwork_targets),
        "apply": args.apply,
        "actions": actions,
        "source_files": source_file_manifest(media_paths),
        "nfo_targets_manifest": nfo_target_manifest(targets),
        "embedded_matroska": args.embed_matroska,
        "embed_existing_nfo": args.embed_existing_nfo,
        "fansub_group": args.fansub_group,
        "media_directories": sorted(str(path) for path in selected_directories),
        "matroska_targets": len(matroska_targets),
        "matroska_unsupported": unsupported_matroska,
        "matroska_actions": matroska_actions,
        "missing_media": missing_media,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
