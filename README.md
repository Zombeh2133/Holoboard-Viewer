# Holoboard JSON Uploader — proof of concept

Accepts the Hoshidori `holodori-node-profiles` version 1 export directly, including multiple profiles, character ID keys, `selectedNodeIds` arrays and `connectCards` socket-to-card mappings. No artwork downloads. A small schematic node locator uses bundled public master data.

Run `Setup.bat` if dependencies are not installed; run `Start.bat`. Open the JSON, select a profile and region, close the game, and compare with your own Steam account. Select one eligible connector change, node unlock or node reset, or choose Apply all nodes and confirm the experimental writes. The app reads fresh account data immediately before writing, checks the account and selected change, sends one ConnectNode, ReleaseNode or ResetNode request, then reads back live state and reports unexpected board differences. No automatic write retries. An uncertain outcome requires a fresh comparison.

This prototype does not reset occupied sockets, remove omitted connectors, move cards equipped on another socket, or guess unknown card aliases. Four known summer aliases (Koyori, Polka, Kobo and Baelz) are mapped to their actual game IDs using the matching live export and public master data. Mapped cards must still be owned and pass every live validation. Node differences appear as individual unlock/reset rows. Unlocking may consume materials, resetting may affect dependent nodes and refunds are not guaranteed. Server eligibility, costs and cascading behavior have not been verified. Batch node writes are sequential and individually verified, not atomic. The root socket S-001 may be absent from selectedNodeIds; the app checks actual live release/connection data instead. No personal JSON file or account token is committed. Only use with your own account; unofficial API access may violate the game's terms. Live write compatibility has not been tested.

Sources: [SkillTree RPC schema](https://github.com/HolodoriDB/holodori-app-protos/blob/main/global/protobufs/rpc/api/skill_tree.gen.proto), [profile exporter client](https://github.com/HolodoriDB/holodori-profile-export).

## Node identification
The table resolves Holomem and card names and shows node effects. Select any row to see a schematic of its actual board grid with the selected node highlighted, or enable Zoom into selected node for nearby node IDs. The preview is read-only and reflects the last live comparison. The bundled Global English metadata is derived from [HolodoriDB master data](https://github.com/HolodoriDB/holodori-db-eng-diff/tree/76f8000e75ca813e377ba32a50fa9b4644d6ebbd); it needs updating when game master data changes and may differ on JP. No additional downloads or dependencies. Costs shown are master-data unlock costs, not predicted refunds.

## Comparison and materials
- **Proposed changes** lists only actual node or connector differences; matching rows are hidden even if an eligibility check would flag them.
- **Materials** totals the unlock costs, live material balances and per-member board points (as reported by User/Get). Refunds are not estimated. The proposed changes tab shows individual costs and blocks unknown or insufficient balances, insufficient level, unknown nodes, mismatched master versions and unsupported connector cards.
- Local adjacency is inferred from orthogonal grid coordinates. Disconnecting a branch or starting an isolated unlock is blocked; this is not an authoritative server dependency graph. JP writes are disabled because the bundled metadata is Global EN. Single writes require individual confirmation; batch node changes require one explicit confirmation for the listed unlocks and resets, then fresh validation between writes. An uncertain result requires a new comparison; no automatic write retries.

## Metadata
Bundled snapshot: Global EN master version e3c663d672b9f9f8eeb87eec60115f4ce37bc4de43ff405fcd1557242395dd54 (2026-12-05, 215 cards). The app checks for metadata updates at startup and when a Global live comparison reports another version. You can also click Refresh metadata. The default source is the public HolodoriDB EN master repository. It may lag the bundled snapshot; incomplete or older card/node sets are rejected, and an unavailable refresh leaves the existing data intact. The optional HOLOBOARD_MASTER_DIR environment variable points at a local checkout of a newer EN master database, including a private fork. No GitHub token is required or stored by the uploader. The refresh cache is in master_cache/board_metadata.json. The server remains the final authority on costs and prerequisites.

## Windows executable
Download `Holoboard-Viewer-Windows-x64.zip` from the [latest public release](https://github.com/Zombeh2133/Holoboard-Viewer/releases/latest). Extract the ZIP and open `Holoboard-Viewer.exe`. No Python installation or Setup.bat is necessary. It uses the same local Steam login and account confirmation workflow as the source version. Refreshed metadata is stored under %LOCALAPPDATA%/HoloboardViewer/master_cache. The build is unsigned; Windows SmartScreen may warn. Only run builds you trust. This remains an unofficial experimental tool; live writes may consume materials or have unexpected effects and may violate game rules.

The executable bundles the upstream AGPL-3.0 profile exporter. The distribution includes upstream notices, license and corresponding source snapshot; review the applicable redistribution requirements for the combined work before sharing. Public releases are hosted in this repository; no GitHub account is needed to download a release asset.

## Batch node changes (v0.2.0)
After comparing an imported preset with your account, select Apply all nodes to confirm all listed unlocks and resets. The app attempts eligible unlocks first, then eligible resets as needed; it recomputes eligibility and verifies the entire board snapshot after each operation. It never writes connector changes as part of this batch. If no eligible node remains, the blocked rows stay visible. Stop batch cancels between requests. Any uncertain or collateral result stops the batch and requires a fresh comparison. Nothing is rolled back automatically; prior successful writes persist. No live RPC tests have been performed.

## Application auto-updater
The Windows EXE checks the HTTPS release feed on startup and through Check for updates. Updates are installed only after approval. The updater validates version, size and SHA-256, runs an offline smoke test, replaces the portable executable and restarts it. The previous binary is retained as .previous and update.log is written in %LOCALAPPDATA%/HoloboardViewer. The updater trusts the configured publisher and HTTPS; builds are not code signed. Do not change the feed to an untrusted source.

The default feed is https://github.com/Zombeh2133/Holoboard-Viewer/releases/latest/download/update-manifest.json. The manifest and executable are published to the public repository's Releases page after the Windows build and smoke test succeed. The built-in GitHub Actions token is used; no separate repository, personal access token or manual publication is necessary. To publish a new app version, increment VERSION in app_update.py and merge to main. Existing releases are not overwritten.

### Migrating from v0.2.0
The original v0.2.0 EXE points to the old, nonexistent release repository. To migrate without manually replacing it, place a text file named update-feed.txt beside the EXE containing exactly:

    https://github.com/Zombeh2133/Holoboard-Viewer/releases/latest/download/update-manifest.json

Then select Check for updates once the v0.2.1 release is published. Alternatively, download the new ZIP from Releases. Subsequent versions use the correct feed by default. Keep the corresponding source archives and licensing information when redistributing.
