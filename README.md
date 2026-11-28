# Holoboard Viewer v0.7

A read-only Windows desktop prototype. **No .hdbest import or export.** It uses the public HolodoriDB profile export library's client and parser directly in memory; the exporter CLI is not run.

## Run
1. Install Python 3.11 or newer (with Tkinter, the default Windows installer includes it).
2. Clone this repository, or download its ZIP, then double-click `Setup.bat` and `Start.bat`.
3. Sign into your own Steam copy of hololive Dreams at least once, close the game, choose the correct region (`us`, `as`, or `jp`), and click **Read live account**. The upstream Steam helper reads the newest local DC login file. Authentication may affect an existing game session. Wrong-region credentials may fail.
4. Select a Holomem, click nodes and equipped connectors, use Fit or zoom, and inspect details. Demo is synthetic, runs offline and needs no credentials. To run it without setup, use `py -3 viewer.py`.

The first live read downloads public master tables from HolodoriDB/holodori-db-eng-diff. The tables are cached locally; uncheck Refresh master data to reuse them. The master tables are a public English data snapshot and may lag game updates or differ from JP. Missing coordinates and unmatched connector lists are reported, not invented. The diagram shows actual master coordinates (Flip Y available); connector offset overlays are previews. Connector effect levels are resolved from CardPotential when available; the master-data range and inferred adjacent-coordinate paths are illustrative. Base bonuses and individual connector effects are displayed separately; exact stacking and final totals are not verified. The viewer stores a minimal local board snapshot after each successful live read, without login credentials or tokens. The upstream schema library caches public schema only.

## Safety and scope
Use only with your own account. The application allows only Auth/Login, Master/Get and User/Get; it contains no board mutation, transfer or preset calls. No account secret is requested in the UI or sent anywhere other than the selected game server by the upstream login helper. No automated refresh or polling of the game. Unofficial API access may be restricted by game terms; use at your discretion. Live authentication and rendering against a real account were not tested in the authoring environment.

## Sources
- https://github.com/HolodoriDB/holodori-profile-export (pinned source downloaded by Setup.bat, original license included in downloaded repo)
- https://github.com/HolodoriDB/holodori-app-protos
- https://github.com/HolodoriDB/holodori-db-eng-diff

Run offline model tests with `py -3 -m unittest -v test_board_data`.

## v0.2
- Centered board with geometric neighbor paths and resize support.
- Public CDN artwork cached locally; failures fall back to connector symbols. Downloads run off the UI thread. Run Setup.bat again to ensure Pillow is installed.
- Connector coverage rings, active effect level from CardPotential, per-node base effect and overlapping connector descriptions.
- Local-only preview on unlocked connector sockets; select an owned card or remove it, then reset to the actual live snapshot. Preview is not an authoritative validation of server placement rules and never writes to the game.
- No exact game bonus stacking or in-game apply functionality yet.

## v0.3 — bulk artwork cache
- **Download / update all art** works without a game login. It refreshes the public catalog, caches a representative image for every card in the master database (including unowned cards), prefetches additional matching card image variants (such as full art and thumbnails), and extracts all readable sprites/textures from matching board/skill-tree image bundles.
- After reading a live account, the app automatically warms artwork using the locally saved catalog, prioritizing currently equipped cards. The viewer stays responsive while the four-worker queue runs.
- Cached images and catalog are stored under `art_cache/`, excluded from Git. Asset identity includes catalog hash/object name, so unchanged assets are reused and updated ones are fetched on an explicit update. Existing v0.2 images remain usable during sync. Cancellation preserves completed entries. Progress reports unavailable entries; the initial sync may take substantial time and disk space.
- **Board art gallery** browses extracted board sprites offline. Board bundle discovery is name-based, and exact node sprite mapping is not yet verified: the live board still uses the existing vector node rendering. The first release does not claim to include assets not discovered by these catalog names.
- Master refresh defaults off (existing local tables are reused); enable it when the game adds cards, or use Download / update all art to refresh the public master tables and catalog together. No new dependencies beyond v0.2.

## v0.4 — saved session
- Refresh live account once after updating. Every subsequent launch automatically restores the most recent successfully saved account, including all board nodes, owned card potential levels and equipped connectors, without logging in or making network requests.
- The status bar shows CACHED, region, account name and the local timestamp of the last successful pull. Use Refresh live account whenever you change boards in-game. A live read replaces the saved snapshot atomically; failed reads do not replace it.
- Saved sessions are stored as ordinary local JSON in `session_cache/last_snapshot.json` (not encrypted; do not share it). This folder is Git-ignored. Login credentials, auth tokens and temporary board previews are not saved. Only the latest account snapshot is retained, regardless of region.
- Clear saved session deletes the local snapshot without deleting artwork or master tables. Offline startup requires the locally cached master tables. Missing/corrupted cache is handled by prompting for a manual refresh, not an automatic login.

## v0.5 — board navigation and game-style rendering
- Left or middle mouse drag anywhere on the board (including nodes); short left click inspects a node. Wheel zooms around the pointer; Fit recenters. Game style can be toggled off.
- Character-colored name banner, pale pattern, grade-sized nodes and effect-specific fallback symbols are recreated from the visual reference, not original game textures.
- The app searches cached board assets for unique effect-icon and member-background matches. Exact names are not verified against a live game catalog. In Board art gallery, select an extracted image and assign it to the current member background or selected node type. Overrides persist in the ignored art_cache directory. Reset removes the override. Use Download / update all art if the gallery has no relevant images.
- Missing/ambiguous assets keep the fallback rendering. No new dependencies or account writes.

- Locked node artwork is displayed with reduced opacity. Copy asset names in the gallery produces a list of extracted asset names for diagnosing the exact icon/background mapping.

## v0.6 — original game sprites
- The board effect art uses the actual `img_skill_icon_tree_<effectType without underscores><iconAssetIdSuffix>` asset names, including shadows. The downloader now recognizes these names and `ui_700_*` / `ui_710_*` board assets.
- Built-in node shells, stars, locks and the graph pattern are also extracted directly from the installed Steam game, via UnityPy and its Addressables bundles (`hololive-Dreams_Data/StreamingAssets/aa`). The **Extract game UI** button detects Steam libraries or lets you select the game folder. **Download / update all art** performs this extraction before CDN downloads when the game is detected. No game files are modified. Only relevant textures are written; unchanged bundle scans are reused.
- Game-style rendering uses the original unlocked/locked red, blue, green and yellow shells by grade, actual effect glyphs, socket artwork, stars and graph tile when present. The original complete member-name background is not yet identified; the viewer retains its member-color fallback and the gallery allows selection of discovered background candidates.
- Asset name evidence: [Holobuilder UI inventory](https://github.com/JSarvise/holobuilder/blob/824f76a471adb047dbb54e988514cb0d163299c7/tools/refresh/ui_assets.json), [Holobuilder UI extraction](https://github.com/JSarvise/holobuilder/blob/824f76a471adb047dbb54e988514cb0d163299c7/tools/refresh/ui_assets.py), [Holodori Planner effect naming](https://github.com/totallynottuco/holodori-planner/blob/main/source/hololive/vendor/shared/account-data.ts). No third-party extracted images are committed; extraction runs on your PC.

- Skill-grant nodes use their actual active-skill icon; level-up frames can contain that icon. The path sparkle is drawn between adjacent coordinates when available; the adjacency remains illustrative rather than a verified unlock graph.

## v0.7 — correct node layering and exact art cache
The dedicated exact-asset pass downloads named effect glyph/shadow and square card-thumbnail bundles into `art_cache/exact_sprites` before the ordinary bulk download. It accepts a matching Unity image, a single unique image or a square card thumbnail, not an arbitrary largest atlas. It records missing/failed assets separately. Unlocked nodes now have branch-colored gradient centers, and locked nodes have muted centers. Connector cards use rounded square thumbnails rather than squeezed portraits. Suspicious identical parameter icons are suppressed and replaced with distinct fallback glyphs. The gallery can save a node-icon contact sheet and mapping to `art_cache/diagnostics` for comparison. Refresh artwork once after updating. Existing saved sessions are unchanged. The full character-name background is still not verified; the game grid and a subdued name/banner remain as fallback.
