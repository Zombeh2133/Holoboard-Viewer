# Holoboard Viewer v0.1

A read-only Windows desktop prototype. **No .hdbest import or export.** It uses the public HolodoriDB profile export library's client and parser directly in memory; the exporter CLI is not run.

## Run
1. Install Python 3.11 or newer (with Tkinter, the default Windows installer includes it).
2. Clone this repository, or download its ZIP, then double-click `Setup.bat` and `Start.bat`.
3. Sign into your own Steam copy of hololive Dreams at least once, close the game, choose the correct region (`us`, `as`, or `jp`), and click **Read live account**. The upstream Steam helper reads the newest local DC login file. Authentication may affect an existing game session. Wrong-region credentials may fail.
4. Select a Holomem, click nodes and equipped connectors, use Fit or zoom, and inspect details. Demo is synthetic, runs offline and needs no credentials. To run it without setup, use `py -3 viewer.py`.

The first live read downloads public master tables from HolodoriDB/holodori-db-eng-diff. The tables are cached locally; uncheck Refresh master data to reuse them. The master tables are a public English data snapshot and may lag game updates or differ from JP. Missing coordinates and unmatched connector lists are reported, not invented. The diagram shows actual master coordinates (Flip Y available); connector offset overlays are previews. The active connector effect-level mapping and precise in-game orientation are not verified; all available effect levels are shown. No account data is written to disk by this viewer. The upstream schema library caches public schema only.

## Safety and scope
Use only with your own account. The application allows only Auth/Login, Master/Get and User/Get; it contains no board mutation, transfer or preset calls. No account secret is requested in the UI or sent anywhere other than the selected game server by the upstream login helper. No automated refresh or polling of the game. Unofficial API access may be restricted by game terms; use at your discretion. Live authentication and rendering against a real account were not tested in the authoring environment.

## Sources
- https://github.com/HolodoriDB/holodori-profile-export (pinned source downloaded by Setup.bat, original license included in downloaded repo)
- https://github.com/HolodoriDB/holodori-app-protos
- https://github.com/HolodoriDB/holodori-db-eng-diff

Run offline model tests with `py -3 -m unittest -v test_board_data`.
