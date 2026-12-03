---
name: plex-nfo
description: "Maintain Plex Video online authority and TMM's offline metadata sidecars on Kex, including NFO/theme/artwork snapshots and optional embedding."
argument-hint: "Optional: show name, rating key, or plan/apply/verify scope"
user-invocable: true
---

# Plex NFO

Maintain Plex TV and movie metadata with Plex online agents authoritative.
TinyMediaManager remains an offline browse/NFO copy; it uses TMDb in the free
version because TVDB artwork/metadata scraping requires TMM Pro. The active
Plex video libraries use `tv.plex.agents.series` and `tv.plex.agents.movie` with
local assets enabled. They do not use the NFO agents, so TMM-owned sidecars do
not override Plex metadata. The former Plex exporter remains available for
exact offline snapshots and rollback, and optional embedding must use an
explicit read-only sidecar path.

## Default Output

Each series gets:

- `tvshow.nfo` in each physical Plex series root
- one episode NFO beside each matching video file
- every Plex provider rating, the selected default rating, and any personal
  `userrating`
- complete episode cast, roles, portrait URLs, runtime, and per-file
  `<fileinfo><streamdetails>` data from each episode detail endpoint
- available series/episode directors and writers in standard NFO fields,
  plus TMM's `<crew>` extension for directors, writers, producers, composers,
  editors, camera crew, and other specifically credited jobs; when no specific
  job is supplied, use the known crew type as TMM's display job label
- Plex's currently selected series artwork as visually verified public URLs:
  poster, fanart, banner, clear logo, square art, and other supported types
- Plex's currently selected season posters as public URLs in the series NFO

Each movie gets one matching movie NFO beside each distinct media stem, with
the same ratings, IDs, cast/crew, runtime, stream details, and selected artwork
policy. A multi-episode file gets multiple `<episodedetails>` blocks in one
NFO. Duplicate versions sharing one filename stem share one NFO.

Use each episode's detail record rather than `/allLeaves` as the metadata
source. Plex's bulk leaf response keeps only abbreviated cast and omits the
provider ratings and stream inventory even with `includeMeta=1`.

AVI, FLV, M4V, MKV, MP4, MPG/MPEG, OGM, TS, WebM, and WMV files are eligible
for NFO sidecars. Only MKV is eligible for managed embedded metadata.

NFO XML cannot embed binary images. Like cast portraits, the series poster is a
remote URL reference. The helper verifies that each public provider candidate
visually matches Plex's selected artwork and reports unmatched optional artwork
instead of substituting a different variant. TVDB-ordered season posters fall
back to the matching TVDB season page when Plex exposes only internal metadata
URLs. Do not create local artwork files unless the user explicitly requests
them. TinyMediaManager 5.3.5's normal Details/Artwork panels display local image
files; its cast-portrait URL/cache fallback does not extend to those panels.

## Optional Local Artwork

Pass `--local-artwork` only for approved scopes. Download the exact verified
public NFO URLs without recompression and retain those links. When a selected
Plex image has no matching public URL, save its collected bytes and use a
relative filename in NFO. An unresolved public URL with `local_file` in the
report is therefore not missing local artwork.

Supported original formats are JPEG, PNG, WebP, and GIF, with a 25 MB limit per
image. Preserve transparency. Series artwork uses `poster`, `fanart`,
`banner`, `clearlogo`, `squareart`, or the corresponding supported type as its
stem. Season posters use `seasonNN-poster`, or `season-specials-poster` for
season zero, beside each series NFO. Movies use `<movie-stem>-<type>` beside
the movie NFO. The extension follows the actual image format.

Existing equal bytes stay unopened for writing. Different bytes require
separate `--overwrite-artwork`; `--overwrite` does not replace images.
Alternate-extension conflicts are refused even with artwork overwrite, so
review and resolve them explicitly rather than creating ambiguous variants.
This option does not download all cast portraits or episode thumbnails and
does not attach image bytes to MKVs.

Update only the selected show using TMM API action `update` with scope `show`
and its exact TMM series path. For `readNfo`, use scope `path` with that same
path. TMM 5.3.5 does not recognize `show` as a read selector: it can acknowledge
an empty job. Verify imported images and crew rather than just API acceptance
or an idle queue. Check NFO hashes afterward; UI lock/unlock actions can attempt
NFO writes even without `writeNfo`. Never change file protections to silence
those writes.

## Native TMM Offline Copy

Run `plex-video/cron/tmm_native_update.py` in `dry-run` mode before applying a
new schedule. Apply mode submits one ordered command list per TMM module:

1. `update` all configured datasources
2. `scrape` scope `new`
3. `downloadMissingArtwork` scope `new`
4. `downloadTheme` scope `new` with `onlyMissing: true` for TV shows
5. `writeNfo` scope `new`

The ordered batch is intentional: TMM must retain the `new` set collected by
`update` in the same command task. Never split it into independent requests,
replace `new` with `all`, or add rename/cleanup actions to the unattended job.
The controller verifies the PLEX connector, TMM idle state, Docker network, and
HTTP API key location; it fails explicitly if another task is active and uses a
nonblocking process lock. Missing-NFO repair is targeted, not a scheduled full
rewrite: from `/docker/plex-video`, `tmm nfo <path>` reloads media information,
downloads missing artwork, and writes only that TMM path. `tmm update <path>` also
performs a targeted update and scrape. Paths may be relative to `/media/videos`.
The direnv-controlled `tmm` command is available after entering the stack folder.

The versioned `tmm-native-update.cron` definition runs every 15 minutes and
appends non-secret JSON events under
`/tank/backups/apps/plex-video/nfo-offline-copy/manifest.reports`. Activate the
cron only after verifying Plex's online agent switch. The cron maintains the
offline TMM copy; it does not select Plex metadata.

Manual `tmm sync`, `tmm update PATH`, and `tmm nfo PATH` calls stream native
TMM log details: datasource updates are yellow, while fresh/scraped items and
missing-artwork downloads are blue. They finish with aggregate datasource,
new-item, metadata, artwork, and duration counts. TMM does not emit per-file
NFO names, so the output reports NFO completion for the selected scope instead
of claiming an itemized write list. Cron keeps machine-readable JSON output and
does not write terminal color codes into the maintenance log.

Missing-only theme download preserves existing `theme.*` files, including
custom edits. The command applies only to TV shows; movie workflows do not
request TV theme downloads.

## Reviewed Missing-Field Supplements

Use `--supplements PATH` for a durable JSON file after approval of the source
policy. Entries are keyed by Plex type and rating key and must contain
matching external IDs:

```json
{
  "schema": 1,
  "items": {
    "show:100": {
      "external_ids": {"tvdb": "42"},
      "crew": {
        "Director": [
          {
            "name": "Verified director",
            "role": "Chief director",
            "source": "https://example.com/official-staff"
          }
        ]
      },
      "artwork": {
        "banner": {
          "url": "https://example.com/banner.jpg",
          "source": "https://example.com/series"
        }
      }
    }
  }
}
```

URLs must be HTTPS without credentials. Verify the actual identities, credits,
image, and sources before adding entries; the loader does not perform research.
Crew keys are `Director`, `Writer`, `Producer`, `Composer`, `Editor`, `Camera`,
and `Other`. Populate only entirely empty Plex categories, not an inferred
union of episode staff. A supplemental image applies only when Plex has no
selected image for that slot. Populated Plex values always win.

The same enriched record feeds NFO and MKV. NFO records the applied sources in
`metadata_sources`; MKV retains `PLEX_METADATA_SUPPLEMENTS_JSON` as well as the
complete NFO XML. Keep the durable file and pass it on every later export,
including planning, verification, and both controller phases. Existing
reviewed sources in NFO or MKV prevent an export without its matching entry.
To intentionally retire supplements, keep an identity-checked entry with
empty/omitted `crew` and `artwork` objects; do not simply omit the configuration.
No automatic external enrichment or Plex write-back occurs.

## Embedded Matroska Metadata

Pass `--embed-matroska` for `.mkv` files when the user prefers self-contained
metadata. The helper merges a managed Plex tag with existing Matroska tags,
sets the segment title, and embeds:

- standard fields for show/episode titles, IDs, season, episode, date, cast,
  crew, genre, provider ratings, and personal rating
- producer credits and a portable `PLEX_CHAPTERS_JSON` copy
- the complete `tvshow.nfo` XML and that file's complete episode NFO XML
- a portable `PLEX_EPISODES_JSON` array for multi-episode files
- `PLEX_SHOW_CREW_JSON`, or `PLEX_CREW_JSON` for movies, including specific
  jobs, and reviewed-source provenance when supplements apply

For subtitle/fansub attribution, pass `--fansub-group "<group>"`. The value is
stored as the managed `FANSUB_GROUP` tag. Without an explicit value, the helper
first preserves the target file's existing group, then infers one only when all
sibling `.mkv` files in that same directory carrying a managed
`FANSUB_GROUP` or `SUBTITLE_GROUP` agree. Conflicting or missing neighbors do
not produce a guess. Direct interactive runs may add
`--prompt-fansub-group` to ask when inference is unavailable; scheduled and
batch runs remain noninteractive. Apply a group only to the selected item/path;
do not pass one value across unrelated releases unless it is correct for all.
For one Plex rating key that contains multiple independently attributed
release directories, repeat `--media-directory <exact-local-directory>` to
limit NFO and MKV planning to those directories. Relative paths are resolved
below the configured filesystem prefix, and every directory must remain within
that root. The batch manifest records the selected directories so
`--changed-only` reruns when the scope changes.

Movies use the corresponding `PLEX_MOVIE_NFO_XML` tag. A multi-episode MKV
keeps its existing segment title and stores every episode in the JSON and NFO
payload instead of inventing one title for the combined file.

Before every write it snapshots track identity, an exact extracted chapter XML
hash, attachment hashes, file mode/ownership, and FFmpeg encoded-stream hashes.
It refuses to finish if any of those values change after `mkvpropedit`. Existing
statistics/unknown tags and attachments are retained. Empty legacy Matroska
tags are discarded because they carry no data and are rejected when rewritten
by `mkvpropedit`. Non-MKV containers remain NFO-only and are reported as
unsupported rather than being remuxed.

## Full-Library Controller

[export_plex_nfo_batch.py](../../../plex-video/nfo-metadata/export_plex_nfo_batch.py) inventories all
six Plex Video libraries and runs the item exporter with a resumable manifest.
It is offline-copy-only and never deletes orphaned sidecars. The canonical files
are tracked in LXC 108 at `/docker/plex-video/nfo-metadata`; execute them with
Kex's provisioned host toolchain at
`/rpool/data/lxc/subvol-108-rootfs/docker/plex-video/nfo-metadata`. The LXC does
not own the Pillow/MKVToolNix runtime. Manifests, reports, and reviewed
supplements remain under `/tank/backups/apps/plex-video/nfo-offline-copy`.
The steady-state native job is maintained under `plex-video/cron`; the old
full-library controller is bootstrap/rollback tooling.

The examples retain the durable reviewed-supplement file. If local artwork is
approved for the entire selected scope, add `--local-artwork` consistently to
every phase; do not infer whole-library artwork approval from a show pilot.

1. NFO planning:

   ```bash
   python3 /rpool/data/lxc/subvol-108-rootfs/docker/plex-video/nfo-metadata/export_plex_nfo_batch.py \
     --manifest /tank/backups/apps/plex-video/nfo-offline-copy/manifest.json \
     --supplements /tank/backups/apps/plex-video/nfo-offline-copy/supplements.json \
     --mode plan \
     --overwrite \
     --workers 4
   ```

2. Review the summary, all failed items, unresolved-artwork exceptions,
   unsupported embedding formats, and the complete reports directory.

3. Sidecar apply:

   ```bash
   python3 /rpool/data/lxc/subvol-108-rootfs/docker/plex-video/nfo-metadata/export_plex_nfo_batch.py \
     --manifest /tank/backups/apps/plex-video/nfo-offline-copy/manifest.json \
     --supplements /tank/backups/apps/plex-video/nfo-offline-copy/supplements.json \
     --mode apply \
     --overwrite \
     --workers 4
   ```

4. Verify:

   ```bash
   python3 /rpool/data/lxc/subvol-108-rootfs/docker/plex-video/nfo-metadata/export_plex_nfo_batch.py \
     --manifest /tank/backups/apps/plex-video/nfo-offline-copy/manifest.json \
     --supplements /tank/backups/apps/plex-video/nfo-offline-copy/supplements.json \
     --mode verify \
     --workers 4
   ```

5. Run a separate MKV embedding phase only after the sidecars are stable. The
   required `--embed-existing-nfo` mode reads each final TMM-owned show, episode,
   and movie NFO, refuses missing sidecars, and reports NFO/artwork actions as
   unchanged while embedding only the MKV metadata tag:

   ```bash
   python3 /rpool/data/lxc/subvol-108-rootfs/docker/plex-video/nfo-metadata/export_plex_nfo_batch.py \
     --manifest /tank/backups/apps/plex-video/nfo-offline-copy/manifest.json \
     --supplements /tank/backups/apps/plex-video/nfo-offline-copy/supplements.json \
     --mode apply \
     --overwrite \
     --embed-matroska \
     --embed-existing-nfo \
     --workers 1
   ```

For a mixed-group series, make one reviewed run per rating key/group and add
one or more `--media-directory` options for the exact homogeneous release
folders. Do not pass a group across the unfiltered rating key.

`apply` deliberately requires `--overwrite`. Use `--changed-only` for
incremental runs. The manifest compares Plex inventory fingerprints, file
size/mtime, NFO/image hashes, local-artwork options, per-item supplement
fingerprints, and the exporter output-format version; new or changed
shows/movies are selected automatically. Items removed from Plex remain in the
manifest as `retired_items`, with `sidecars_retained=true`; review them separately
instead of deleting files implicitly. A failed resumable run can be narrowed
to its transient failures with `--retry-failed`; successful items stay checkpointed.

## Safe Workflow

1. Run the helper without `--apply`; review the complete action manifest.
2. Confirm the Plex library root, local filesystem prefix, episode count,
   ordering, metadata totals, resolved/unresolved artwork, NFO target count,
   and Matroska target/unsupported counts.
3. Before MKV writes, verify dataset snapshot protection and a current recovery
   checkpoint. Re-run the same reviewed command with `--apply`. Require
   `stream_hash_verified` for every changed MKV and `hash_verified` for every
   selected local image.
4. Re-run without `--apply` and require every NFO, image, and Matroska target
   to be `unchanged`.
5. For the initial bootstrap only, update the reviewed datasource scope and
   issue `readNfo` for the selected shows. After cutover, run the native TMM
   controller instead; never mass-write existing records from an unattended job.

The helper refuses NFO collisions unless `--overwrite` is explicit. Individual
NFO/image replacements are atomic, but the complete output set is not:
artwork, MKV metadata, and NFOs are written sequentially. Inspect actual files
after a failure before retrying. Without `--embed-matroska`, it never changes
video containers. Without `--local-artwork`, it never writes images. It never
changes media filenames, Plex settings, or TMM scraping/renamer policy.

## Helper

Run
[export_plex_nfo.py](../../../plex-video/nfo-metadata/export_plex_nfo.py) on the
**Kex host** as root from the guest checkout's rootfs path:
`/rpool/data/lxc/subvol-108-rootfs/docker/plex-video/nfo-metadata`. It reads the
existing Plex token only inside LXC 108 and keeps it out of command lines and
NFO files. Run [test_export_plex_nfo.py](../../../plex-video/nfo-metadata/test_export_plex_nfo.py)
before using it on media. Windows-only checks can hide case-only fixture path
mismatches. Before deploying a changed combined writer, exercise its actual
apply path on a disposable MKV with chapters, an attachment, and an unmanaged
tag, then require a second unchanged run:

```bash
code=/rpool/data/lxc/subvol-108-rootfs/docker/plex-video/nfo-metadata
python3 -B -m unittest discover -s "$code" -p 'test_export_plex_nfo*.py'
ruff check --isolated --select E4,E7,E9,F "$code"
```
