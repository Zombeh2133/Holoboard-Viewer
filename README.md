# Holoboard JSON Uploader — proof of concept

Accepts the Hoshidori `holodori-node-profiles` version 1 export directly, including multiple profiles, character ID keys and `selectedNodeIds` arrays. Non-root connector socket IDs in `connectCards` (`S-002` through `S-004`) are treated as **node unlock targets** even if absent from `selectedNodeIds`. Node batches do not equip cards. The separate **Connectors (experimental)** tab supports all four connector sockets, with a bulk option for eligible active placements; locked socket activation remains a single experiment. Relocation and removal remain manual. No artwork downloads. A schematic node locator uses bundled public master data.

Run `Setup.bat` if dependencies are not installed; run `Start.bat`. Open the JSON, select a profile and region, close the game, and compare with your own Steam account. Select an eligible node unlock/reset, use Apply all nodes to match the JSON's nodes, or use Reset all nodes to target every unlocked non-root node on your account (including members not in the JSON). Node operations are confirmed and send only ReleaseNode or ResetNode. A separate, explicitly confirmed connector test sends only ConnectNode. Every operation is verified against refreshed account data. No automatic write retries. An uncertain outcome requires a fresh comparison.

Node differences appear as individual unlock/reset rows, even at sockets holding connectors. The connector tool can place or replace cards on S-001/002/003/004; it never sends a removal, relocation or blank-card request. The root node itself remains immutable. ResetNode may cause the game to automatically detach a connector from a reset socket; this is accepted only when verified at the targeted socket. Other connector changes cause the batch to stop. Reset all cannot reset the root socket S-001 and cannot guarantee detachment of any equipped cards. Unlocking may consume materials; resetting may affect dependent nodes; refunds are not guaranteed. Server eligibility, costs and cascading behavior have not been verified. Batch node writes are sequential and individually verified, not atomic. No personal JSON file or account token is committed. Only use with your own account; unofficial API access may violate the game's terms. Live write compatibility has not been tested.

Sources: [SkillTree RPC schema](https://github.com/HolodoriDB/holodori-app-protos/blob/main/global/protobufs/rpc/api/skill_tree.gen.proto), [profile exporter client](https://github.com/HolodoriDB/holodori-profile-export).

## Node identification
The table resolves Holomem and card names and shows node effects. Select any row to see a schematic of its actual board grid with the selected node highlighted, or enable Zoom into selected node for nearby node IDs. The preview is read-only and reflects the last live comparison. The bundled Global English metadata is derived from [HolodoriDB master data](https://github.com/HolodoriDB/holodori-db-eng-diff/tree/76f8000e75ca813e377ba32a50fa9b4644d6ebbd); it needs updating when game master data changes and may differ on JP. No additional downloads or dependencies. Costs shown are master-data unlock costs, not predicted refunds.

## Comparison and materials
- **Proposed changes** lists actual node differences only; connector card assignments are shown separately in **Connectors (experimental)**.
- **Materials** totals the unlock costs, live material balances and per-member board points (as reported by User/Get). Refunds are not estimated. The proposed changes tab shows individual costs and blocks unknown or insufficient balances, insufficient level, unknown nodes and mismatched master versions.
- Local adjacency is inferred from orthogonal grid coordinates. Disconnecting a branch or starting an isolated unlock is blocked; this is not an authoritative server dependency graph. JP writes are disabled because the bundled metadata is Global EN. Single writes require individual confirmation; batch node changes require one explicit confirmation for the listed unlocks and resets, then fresh validation between writes. An uncertain result requires a new comparison; no automatic write retries.

## Metadata
Bundled snapshot: Global EN master version e3c663d672b9f9f8eeb87eec60115f4ce37bc4de43ff405fcd1557242395dd54 (2026-12-05, 215 cards). The app checks for metadata updates at startup and when a Global live comparison reports another version. You can also click Refresh metadata. The preferred source is `Zombeh2133/holodori-db-eng-diff`. If private, the viewer uses an existing GitHub CLI login (`gh auth login`) with read access to that repository; no token is embedded or stored by the viewer. The public HolodoriDB EN repository is a fallback and must match the live Master version before writes. Incomplete or older card/node sets are rejected, and an unavailable refresh leaves the existing data intact. `HOLOBOARD_MASTER_DIR` remains an explicit local checkout override. Clear an old placeholder with `Remove-Item Env:HOLOBOARD_MASTER_DIR -ErrorAction SilentlyContinue` in PowerShell. The refresh cache is in master_cache/board_metadata.json. The server remains the final authority on costs and prerequisites.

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

## v0.2.2 — Board path validation
The local board graph is inferred from coordinates, not authoritative game dependencies. Unrelated disconnected branches no longer prevent otherwise eligible operations. A connector explicitly included in a preset now implies its socket must be unlocked, even if the socket is omitted from selectedNodeIds. If a valid-looking preset remains blocked solely by inferred connectivity, enable **Let game validate uncertain paths**, review the warning, and try one node first. Apply all nodes prefers locally eligible paths and only then considers game-validated paths. All requests still require confirmation, valid metadata, materials, level, ownership and socket checks as applicable. A rejected or unexpected operation stops the batch; no automatic retry or rollback. Equipped connector removals and relocations still require manual changes in the game; the blocked row identifies the current socket. This mode is experimental and may have cascading reset effects.

## v0.2.4 — Account-wide reset and connector skipping
After comparing the selected JSON preset with the game, choose **Reset all nodes** to preview and confirm a reset across every Holomem board returned by the live account, including members not in the JSON. This deliberately resets even nodes already matching the desired layout. The confirmation shows the total scope and the log lists all targeted members.

Occupied sockets and their inferred supporting paths are retained. The rest of the eligible nodes on those same boards are reset; an equipped connector does not cause the entire board to be skipped. Where an occupied socket has no known path to the root, its inferred component and arm are retained conservatively. Other boards are still processed. Local board geometry is not an authoritative server dependency graph. Unknown boards or mismatched regional master data remain blocked. Apply all nodes continues to apply the selected JSON's eligible node differences, skipping occupied connector sockets and protected paths, even with game path validation enabled. Unsupported connector removals and relocations remain visible for manual correction; the node batch does not send connector writes.

ResetNode accepts a repeated node list, so the app requests one explicitly confirmed list per eligible character, verifies the entire live board state after each response, and stops on an uncertain or unexpected outcome. Stop batch cancels between characters. After successful verification the original preset and proposed changes are refreshed, but nothing is automatically reapplied. Select Apply all nodes separately. Refunds and live reset semantics have not been verified.


## v0.2.5 — Node-only reset and apply (supersedes prior connector rules)
Reset all nodes now targets every unlocked non-root node on every account Holomem, regardless of attached connectors or their supporting paths. Root S-001 cannot be targeted by ResetNode. The app never sends connector placement, removal or replacement requests; connectCards in the JSON have no effect on node targeting. Apply all nodes also uses only selectedNodeIds, so connectors never create or block node differences. A game-side connector removal at a reset socket is accepted after verification, but the app does not directly remove cards, and connectors still equipped afterwards must be managed manually. Unknown nodes, stale metadata and unverified JP rules still block affected boards. An unexpected game response stops the batch; no automatic retry or rollback.


## v0.2.6 — Smart unlock paths and blocker diagnostics
A local board layout is an approximation, not the game's authoritative dependency graph. After a comparison, Proposed changes now explains inferred missing path nodes and hard blockers separately. **Copy blocked node report** copies every blocked member/node and its diagnostic for review.

**Add missing path nodes** is OFF by default. When enabled for Apply all nodes, the app computes possible orthogonal routes from S-001 through the master-data grid and adds the fewest inferred extra nodes it can find for each selected target (greedy path reuse, not a proven global minimum). It shows the extra nodes in an explicit confirmation, including the warning that they may consume more materials or points. No extra nodes are sent without confirmation. It does not change the original JSON; successful extra nodes remain in the session plan and in the game. Comparing the unchanged JSON later can suggest resetting them, so update/re-export the preset before applying it again.

The usual strict order unlocks nodes reachable through already-unlocked paths first, verifying the live board after each RPC. Hard level/material blockers are not hidden by path warnings. If uncertain paths remain, **Let game validate uncertain paths** is a separate, optional override. A game rejection or unexpected outcome still stops the batch; no automatic retries or rollback. The tool never sends connector writes. Only non-root nodes are eligible for node operations. JP and mismatched master data restrictions remain.


## v0.2.7 — Unlock connector sockets before dependent nodes

Previous node-only builds ignored `connectCards` entirely, which could omit the `S-002`/`S-003`/`S-004` socket node needed for a branch. Apply all now includes these socket IDs when present as keys in the imported preset. They are regular `ReleaseNode` targets: the app never sends `ConnectNode` to install their cards, so card placement remains manual. The root `S-001` is never released/reset. Equipped sockets count as active for local route inference, even if the exporter does not report those sockets in its released-node list; the tool never resets a socket missing from the game's released-node list. **Add missing path nodes** can still suggest inferred socket nodes not explicitly listed in the JSON, with a confirmation before spending anything.

**Connector detach limitation:** The published `skill_tree.gen.proto` has `ReleaseNode`, `ResetNode` and `ConnectNode`, but no separate `DisconnectNode` method. `ConnectNode` includes an optional/nonvalidated `card_id` string; empty ID may conceivably mean removal, but no verified live semantics have been established. This release intentionally does not send an untested blank-card request. Reset all continues to target unlocked non-root nodes and explicitly warns about installed non-root connectors; `ResetNode` might detach cards or reject resetting occupied sockets. Remaining cards must be detached manually in game. No live RPCs were performed during development.


## v0.2.8 — ResetNode clears equipped connector sockets

Observed in-game behavior: resetting an occupied socket with `SkillTree/ResetNode` removes both its unlocked node and its equipped card. **Reset all nodes** now targets the union of explicitly released nodes and equipped connector socket IDs for every Holomem, excluding immutable root `S-001`. This includes occupied sockets that the live export omitted from `releasedSkillTreeNodeGroupIds`. ResetNode is still the ONLY write operation used for removing cards via a socket reset: no speculative blank-card `ConnectNode` call is sent.

After each board reset, the app verifies that all targeted nodes are no longer released and that **every card at a targeted socket has been detached**. Unrelated nodes, connectors and owned inventory must be unchanged. It immediately stops on uncertain responses, failed verification or game rejection; it does not automatically retry or roll back. The normal single-node reset path is held to the same rule, and Apply all can reset unwanted equipped non-root sockets when comparing with a preset. Card placement remains manual.

The root `S-001` is never reset, and server eligibility still applies. Newly targeted occupied-only sockets are not guaranteed to be accepted by every server build until tested; a rejection stops the operation instead of retrying.


## v0.2.9 — Native multi-node RPC batches for Apply all nodes

`SkillTree/ReleaseNode` and `SkillTree/ResetNode` both accept **repeated** `node_group_ids`. Apply all nodes now sends up to **10 nodes per RPC** by default, configurable via **Nodes / RPC** (1, 5, 10 or 20). Only one Holomem and one method (release or reset) are included in each request; it never creates connector card-placement RPCs. The app reads and verifies the entire live board after each **batch** instead of after every single node, reducing calls substantially for large imports.

Batch selection is **conservative**. It first chooses locally eligible nodes, simulates each chosen node and deducts its known material/board-point costs before selecting the next, preserving inferred root-out unlock and leaf-in reset order. Unknown or uncertain path changes are sent **one node per request**, even if the configured batch size is larger. It cannot guarantee the server will validate all dependencies within a multi-node request: the first unexpected rejection or collateral change stops the operation without retrying. No automatic split/retry of rejected batches is performed. Choose **1** to return to the original single-node behavior. The user must confirm the total unlocks/resets and configured batch size before starting, and **Stop batch** cancels between verified requests. Progress is reported in verified node counts and grouped node IDs; the configured size is a **maximum**, not a promise that every batch is full.

Account-wide Reset All keeps its existing separate bulk reset (one operation per eligible member) and is unaffected by this setting.


## v0.3.0 — Game-selected auto-route endpoint unlocks (fewer RPCs)

The game board's own UI says a distant target uses the route with the **fewest materials**, automatically unlocking earlier nodes along that route. **Use game auto-route to distant nodes (fewer RPCs)** is enabled by default for **Apply all nodes** and requires an explicit confirmation before sending any RPC; uncheck it to use the previous v0.2.9 native sequential batch planner.

When enabled, the importer prioritizes a distant node that appears likely to cover several of the JSON's still-locked nodes. It sends a **single ReleaseNode endpoint per RPC** (not a bundle of guessed future nodes), then retrieves the complete live board. Verified game-unlocked intermediate nodes that were in the JSON are counted immediately toward progress; no separate RPC is sent for them. The heuristic only chooses the candidate endpoint; it does **not** claim to know which route the server will buy. The endpoint must pass hard level/material/master-data checks, but the server may reject it if the full route costs more than available or is otherwise ineligible. A rejected or ambiguous result stops the batch without automatic retry.

The game's route may include additional intermediate nodes **not in the JSON**. On a confirmed response, the importer accepts only known additions connected to the active tree, with any outside-JSON nodes on a verifiable path to the endpoint (using approximate orthogonal master-data geometry), and no changes to other boards, equipped cards or owned inventory. Verified extra nodes are added to the **in-memory session profile only**, so Apply All won't reset them on the next step. It does NOT edit your JSON. Re-export or revise the preset if you want to retain these nodes in future imports; selecting the old JSON again may offer to reset them. The confirmation explicitly warns that automatic paths may spend materials/board points on more nodes than specified in the JSON. More than 60 unlocked nodes in a single endpoint request are treated as an uncertain result and stop the process.

The **Nodes / RPC** selector continues to govern **ResetNode** batches and ReleaseNode batches when auto-route is disabled. The auto-route mode uses one endpoint per ReleaseNode call intentionally, since each endpoint may already unlock many intermediate nodes. Reset all continues its original bulk-per-member implementation. No developer-side live account writes were performed; test results cover simulated server responses, not guaranteed game-server acceptance.


## v0.3.1 — Fix failed first RPC in v0.3.0 auto-route

**v0.3.0's endpoint-only ReleaseNode experiment is retired.** The game UI displays an automatic lowest-material route when selecting a distant node, but the protocol does **not** establish that sending only that endpoint in an RPC will buy its path; it may be rejected before any node is verified. For safety, **Prioritize connected route batches (experimental)** is now **OFF by default**. The default Apply All path uses the bounded native repeated-node ReleaseNode batches from v0.2.9.

When the route-batch option is explicitly enabled, it chooses a root-connected route whose missing nodes are already in the approved JSON plan and whose prerequisites and cumulative resources pass local checks. It sends those **full node ID lists in one ReleaseNode RPC**, in root-to-target order, capped by **Nodes / RPC**. It does **not** send an isolated distant endpoint and does **not** invent or purchase unapproved intermediate nodes. When no eligible route can be assembled, it falls back to the normal bounded batch planner. The game's own cheapest-material routing is not replicated or guaranteed; geometry is approximate and server rejections remain possible.

The error dialog distinguishes (a) a write/RPC failure, (b) a follow-up User/Get failure and (c) a live-board verification mismatch. It reports the Holomem, operation, node IDs, error type, and available HTTP/gRPC status without displaying raw exception text that might contain credentials or server payloads. Any failure stops **without retries** because a write's outcome can be uncertain. To recover from a **0/N verified** failure, use **Compare with game** to re-read the actual board before trying again, and start with **Nodes / RPC = 5 or 10**. No live write tests are performed during CI.


## v0.3.2 — Prevent gRPC INVALID_ARGUMENT on missing connector paths

A failed Luna Y-009 ReleaseNode returned HTTP 200 / gRPC status 3 (INVALID_ARGUMENT). The board comparison identified S-004 as a missing prerequisite for that branch; an HTTP 200 only reports transport success, not game RPC success. The issue can also arise from other server-side validation, so the exact cause of the rejected write is not provable from this status alone.

Apply All is now conservative even when **Let game validate uncertain paths** is enabled: it never submits locally disconnected unlocks from a bulk import. It checks which non-root connector socket, if any, every inferred root-to-target path crosses and blocks that branch until the socket is actually unlocked. It will NOT reset other members' connector sockets while wanted unlocks remain blocked. The game-path override remains available only for explicitly confirmed single-node experiments.

If an imported JSON contains an outer branch but omits an essential connector socket, **Copy blocked node report** identifies the missing socket. Select **Add missing path nodes** to preview a *separate, explicitly approved* session-only plan that includes the missing connector and any intermediate nodes. Inspect the extra material/board point costs; the original JSON is not modified. After a successful unlock, the importer will attempt downstream nodes in safe connected order and verify each RPC batch against the live account.

These are safety checks derived from board coordinates, which remain an approximation of the server's real graph. If the route cannot be validated, Apply All skips it rather than submitting a high-risk request. The tool does not bypass the server's additional level/material/content unlock requirements. Reset All is still a separate, explicitly confirmed operation.


## v0.3.3 — Automatically purchase missing connector socket nodes as standalone RPCs

For a desired outer branch such as Himemori Luna Y-009, **Apply all nodes** now detects a missing mandatory connector socket (e.g. S-004) even when that socket is absent from both selectedNodeIds and connectCards. A connector socket is a node that can be purchased with SkillTree/ReleaseNode **without installing any card**. The app creates a separate session-only copy of the JSON with just those required connector nodes included, leaving the uploaded JSON unchanged. This behavior applies automatically; no **Add missing path nodes** checkbox is necessary for mandatory sockets.

**Before any account write**, the Apply All confirmation prominently identifies every additional socket by Holomem and node ID, its known materials and board-point cost and balances, and warns that these purchases are outside the uploaded JSON. Each eligible socket is purchased using **one ReleaseNode RPC containing only that socket ID**, no matter which Nodes / RPC size or route-batch setting is selected. The tool then reads the live board, checks that the socket was unlocked and no other board or card changed, and only then considers dependent nodes such as Y-009. No ConnectNode/card-install RPC is sent.

The Compare status shows the number of additional mandatory sockets it would offer at Apply All. The in-game socket can remain empty. If a socket is already unlocked or equipped, it is not repurchased. If the socket is blocked by other prerequisites, missing metadata, levels or resources, it is **not forced**: use the opt-in **Add missing path nodes** mode for a reviewed bridge plan or inspect the blocker report. These socket unlocks are a session-only addition; re-export the preset to retain the sockets in the original JSON and avoid future comparisons proposing to reset them. Game RPC validation remains authoritative; rejected or unverified writes stop without retries.


## v0.3.4 — Empty socket RPC safety correction

Live evidence: Himemori Luna `chr-00028` with `ReleaseNode(node_group_ids=["S-004"])` was rejected with HTTP 200 / gRPC status 3 (INVALID_ARGUMENT), even though the master data recognizes S-004 and the UI may permit activating an empty connector socket. Therefore **the RPC that the official game uses to activate an empty socket is not yet verified**. A valid protobuf payload alone does not establish server eligibility or the correct operation. The tool must not guess another write method such as ConnectNode with an empty card ID.

The v0.3.3 attempt to automatically add missing mandatory connector sockets and purchase them with standalone ReleaseNode is disabled. Compare now reports the needed connector socket and the node's cost. Apply All **never sends ReleaseNode for S-002/003/004 when the socket is locked**, even with game-path validation enabled, whether the socket was named by the JSON or inferred as required by a branch. Instead it continues only unrelated eligible connected node unlocks; dependent branches remain blocked, and no unrelated reset runs until requested unlocks are finished.

**Recovery:** Open the game, activate the empty connector socket manually (no card needs to be attached), close the game, then select **Compare with game** to re-read the actual released-node state. Only after the socket is shown active should the app attempt the dependent branch. This is a safe workaround, not a confirmed automatic connector solution. If the socket is activated in game yet still reported locked after comparing, examine how the game stores cardless connector activation in the account snapshot before any further RPC experimentation. No live RPCs were run during development.

**Preserving manually activated sockets:** When the game reports a previously missing required socket as released/equipped, Compare and Apply All retain that socket in the session-only desired board even if the uploaded JSON omits it. The app does not plan to reset the socket after unlocking the downstream branch. Your original JSON stays unchanged; re-export if you want it to explicitly retain that socket later.


## v0.3.5 — Opt-in one-shot later-node auto-route experiment

The official game UI can purchase a route when the player chooses a distant node, but this **has not been verified for direct `SkillTree/ReleaseNode` RPC calls**. In fact, a direct `Y-009` request was previously rejected when `S-004` was locked, and a direct `S-004` request also failed with gRPC INVALID_ARGUMENT. Do not assume the UI's auto-route applies to the RPC.

A new **Try distant-node auto-unlock once (experimental)** option is **OFF by default**. When explicitly enabled and confirmed, Apply All chooses **one** deeper desired node behind a missing connector socket (`S-002`/`S-003`/`S-004`) using current board geometry and hard prerequisite checks. It attempts exactly **one ReleaseNode RPC containing only that target**, rather than directly buying the connector. If the game rejects it, the batch **stops immediately**, sanitizes the error, and does not retry or move to another target. The user must Compare with game before another attempt.

If the game accepts the distant target and auto-unlocks the connector/path, the tool reads the live board, checks that the target **and previously locked connector** are now active, rejects any unrelated board or connector-card changes, validates known and connected new nodes, and counts all desired nodes automatically unlocked by the game as completed. Any additional verified route nodes, including the connector socket not present in the JSON, are kept in a **session-only** target profile to prevent accidental reset by the remainder of Apply All. The uploaded JSON is not modified, and extra node purchases may consume additional materials/board points. No other speculative target is attempted in the same Apply All run; normal connected batching resumes after a successful test. Re-export the board if you want to permanently preserve automatically purchased path nodes.

The feature is intended to *test* whether the game UI's auto-route is also supported by the direct RPC. A successful outcome must be observed live; offline tests simulate game responses only. The existing checked connected-batch importer and manual connector activation remain the defaults.


## v0.3.6 — Manual connector instructions and full-height activity log

The unsuccessful **Try distant-node auto-unlock once** experiment has been **removed**. The official game's visual auto-routing is not proven to work through our ReleaseNode RPC, and attempts to buy a locked empty connector or a later node remotely returned INVALID_ARGUMENT. The app will not automatically retry those operations. Normal verified Apply All batching, the optional connected-route batching mode, and account-wide Reset All remain available.

When a batch reaches a missing connector (for example **La+ Darknesss / S-004**), the app skips the blocked branch and clearly tells you **which Holomem and connector socket to buy manually in game**, without equipping a card. The exact manual-unlock instructions appear in Compare's activity log, in the blocked-path warning, and in the result after an incomplete Apply All. Once the socket is activated in game, use **Compare with game**, then **Apply All Nodes** again. The app preserves any required already-active connector sockets in its session profile rather than trying to reset them.

The old 4-line log below the board has been replaced with a dedicated, full-height **Activity log** tab beside **Proposed changes** and **Materials**. It supports long scrolling, text selection, **Copy log** to clipboard, and **Clear log**. Stopped, failed, or incomplete batches automatically switch to the Activity log tab so diagnostic messages remain readable. The log is in memory only (not written to disk). The Windows GUI smoke test exercises the three-tab layout and log clearing. The normal importer and RPC batching logic are otherwise unchanged.


## v0.3.7 — Skip unsupported operations; complete manual-node inventory

**Apply all nodes** now continues to every remaining eligible node when an unrelated node is blocked by a missing path, connector socket, unknown node metadata, insufficient materials/points, unverified requirements or other known preflight restrictions. It purchases eligible unlocks first; after those are exhausted, it also processes safe resets on **other Holomems**. It defers resets on a member whose required unlocks remain blocked, because resetting that member could break prerequisites. No unsupported connector socket activation is attempted.

If the game returns **gRPC status 3 (INVALID_ARGUMENT)**, the tool first reads the account again and checks the released/equipped board nodes, card inventory, master version, materials and board points. **Only if all of those remain unchanged** can it safely continue. For a rejected multi-node batch, it switches to isolated single-node RPCs to identify exactly which node the server rejects (without resending the failed group). A rejected single node is placed on the manual list and never retried in that run. **Any other error, unverified readback, changed board, card, material or point balance still stops immediately**, because the write outcome is uncertain. Nothing is silently rolled back.

A new, always-visible **Manual actions** tab beside Proposed changes, Materials and Activity log lists **every** blocked, unsupported, skipped, server-rejected or deferred requested node and any required connector socket absent from the JSON. Each row contains the Holomem name and ID, node ID, operation and full reason. There is **no 10/12/125-item display cap**: use the scrollbars to browse all rows, **Copy full manual list** to copy all entries, or **Save manual list...** to export the complete UTF-8 .txt report. The list is populated on Compare with game and updated after Apply All; incomplete batches automatically open this tab. Once missing nodes are handled manually in the game, click **Compare with game** and Apply All again.

This behavior applies to **Apply all nodes**. **Reset all nodes** is a separate, destructive account-wide workflow with its own stricter preflight and verification; uncertain reset outcomes are not silently skipped. All tests are offline simulations; no live game writes were performed.


## v0.3.8 — Recognize current master-data player-level condition enums

Fixes a false "Unsupported node requirement" blocker on ordinary All Members green-board nodes such as **Momosuzu Nene G-009**, G-008, G-010, G-011 and similar level-gated nodes. The master-data exporter now spells enum values as `ConditionType_CONDITION_TYPE_PLAYER_LEVEL` and `ConditionMinMaxType_CONDITION_MIN_MAX_TYPE_MIN`, while older bundled metadata uses the shorter `CONDITION_TYPE_PLAYER_LEVEL` and `CONDITION_MIN_MAX_TYPE_MIN`. Both are the *same player-level minimum requirement*, but the validator previously recognized only the older spelling, incorrectly marking otherwise valid nodes unsupported.

The preflight checker now accepts **both exact variants**, evaluates the required level, and still checks available materials, board points, live geometry, and connector prerequisites. It **does not bypass genuinely unknown condition types**. Tests cover G-009 at player level 30 with the current enum spelling, insufficient levels/cubes, acceptance of older metadata, and rejection of unrelated condition types.

After updating, click **Compare with game** to recalculate status using the corrected validation. Nodes may still be blocked for other legitimate reasons, and normal RPC verification remains in place.


## v0.3.9 — Prioritize verified green-node resets when Green Cubes run short

**Apply all nodes** now evaluates the total **Green Cube** cost of remaining desired node unlocks using their current master-data resource requirements (`item-skill_tree_allmember-1`). When that combined cost is greater than the actual live cube balance, the app **first resets eligible green-cost nodes already marked for removal by the imported JSON**, including on a Holomem that also needs new green unlocks. The reset must pass existing dependency/geometry preflight checks. No unrequested nodes are reset; **Reset all nodes** remains a separate, explicitly confirmed operation.

The initial Apply All confirmation shows the Green Cube shortage, the number of eligible approved green-node resets, and a warning that refund amounts are not guaranteed. Resets are verified against the live board just like ordinary operations. After every successful reset RPC, the app **reads Green Cube balances again** and replans the remaining work. The reset does not count as a predicted refund, and unlocks remain blocked if the game refunds too little or nothing; these will appear in **Manual actions**.

When the live balance is already sufficient for all requested Green Cube unlocks, normal unlock-first ordering stays unchanged. If the shortage cannot be addressed by an eligible approved reset, other safe node operations still proceed as usual, without guessing at extra refunds. Existing safeguards for unsupported connectors, unexpected server changes, and uncertain RPC outcomes remain intact.

Offline tests cover a reset supplying the exact missing Green Cubes, a partial refund, no refund, ample initial cubes, a cumulative shortage even when one unlock is individually affordable, and forbidding resets on nodes that are still desired by the preset. No live game writes were performed during development.


## v0.3.11 — Experimental single connector placement

Compare with game after importing a Hoshidori preset, then open **Connectors (experimental)**. The tab lists mismatched explicit `connectCards` assignments (live card, target card, socket state, eligibility). Select one eligible S-002/S-003/S-004 row and click **Apply selected connector**. The confirmation identifies your account, Holomem, socket, exact current and requested card IDs, and known socket unlock costs if the socket is locked.

The Global protocol defines `SkillTree/ConnectNode` with scalar string fields 1 = character_id, 2 = node_group_id, 3 = card_id. This test sends exactly that RPC once, in a separate connector-only session. No ReleaseNode or ResetNode is sent by this action. A locked socket with a connected path may or may not be activated by ConnectNode itself; the server behavior is unverified. An already-active socket can also be tested. A matching card is not resent.

The experiment requires the current master version, ownership, a known card ID (including recognized preset aliases), available balances, and a valid non-root socket. Locked sockets also need the known level, point/material cost, and a locally connected path. Cards already connected to another socket are blocked conservatively to avoid unapproved relocations. No card is inferred for a socket without an assignment, and root changes, removals and JP remain manual.

Before writing, the tool rechecks the approved account, board/card state and balances. Afterwards it verifies the requested card, permits only the selected socket's activation, checks unrelated boards and owned cards, and accepts no unexpected material/point changes beyond the approved unlock cost. An equipped socket counts as active even when omitted from the released-node list. On an error or unexpected result, inspect the game and Compare again. The Activity log records the sanitized RPC result. No automatic retry or rollback, no bulk connectors, and no live game writes during development. The existing node-only batch and reset behavior remains unchanged.


## v0.3.12 — All connector sockets and verified active placement batches

A live test successfully placed the requested card on Hakui Koyori's active S-003 socket, and the viewer verified the resulting board. The Connectors tab now supports card assignments at **S-001 through S-004**, including the always-active root socket S-001. This only changes the root's assigned card, not the root node itself. Other socket types use the same schema; their live behavior has not yet been independently verified.

**Apply all active connectors** confirms the eligible active assignments in the imported JSON, then sends one ConnectNode RPC at a time in a connector-only session. Each placement rechecks the last verified state before sending and verifies card ownership, board state and balances afterward. It stops on rejection, unexpected changes or cancellation. It does not include any locked sockets, unknown/unowned cards, potentially relocated cards or conflicting duplicate target card IDs. Manual removals are still excluded.

**Apply selected connector** remains the separate single locked-socket experiment. The existing checks require an owned assigned card, a connected path and the known unlock cost/level. The request may activate the selected locked socket and place the card, but this behavior has not been confirmed in the game; no speculative ReleaseNode or bulk socket purchase is attempted. A verified result on a locked socket is needed before expanding that mode. No live game writes were made during development.


## v0.3.13 — Separate experimental socket purchase and card confirmation

A live ConnectNode request on Ina's locked S-003 returned gRPC 3, and the viewer verified the board and balances were unchanged. The user confirmed the game presents a separate socket purchase confirmation before card selection. The exact server behavior is still unknown, but the next controlled experiment is to use `ReleaseNode` for the empty socket first, followed by a distinct, approved `ConnectNode` request once the socket is verified active.

In the Connectors tab, select an eligible locked socket with an explicit JSON card assignment and click **Purchase selected socket (test)**. The confirmation identifies the member, socket, and known material/point costs. The isolated purchase session sends one ReleaseNode RPC containing only character_id and a single node_group_id; no card ID or other path nodes are sent. The viewer verifies the purchased socket is explicitly released, all existing cards and other nodes/boards are unchanged, and balances remain within the approved cost. If verified, the selected row becomes active/empty. Only then can you separately confirm **Apply selected connector** to equip the assigned card.

Locked sockets are no longer sent directly to ConnectNode; active and bulk card placement remain unchanged. The existing node-batch guard against locked connector purchases and all dependency, ownership, metadata and cost checks remain in place. Because earlier standalone socket ReleaseNode requests were rejected, this is a single test rather than an assertion that purchasing works. No retries or speculative alternate RPCs, and no automatic placement after purchase. No live requests were sent during development.


## v0.3.14 — Apply all active connectors, including replacements

**Apply all active connectors** now includes every eligible active socket explicitly assigned in the imported JSON, including occupied sockets and repeated target card IDs. The current card is replaced by the requested one using the same single ConnectNode RPC as **Apply selected connector**. Where possible, an approved replacement that frees a card is sent before another approved placement of that card. No unapproved removal, reset, socket purchase, or relocation RPC is sent.

The confirmation reports replacement counts and shows current → requested cards. The server still decides whether the same card can be used in multiple sockets. Each write is verified against the live snapshot: the selected socket must contain the requested card, all other cards/boards must remain unchanged, and no materials or points may be spent. A definite gRPC 3 rejection with a fresh unchanged state is logged and skipped so other approved placements can proceed; no automatic retry. Any uncertainty or unexpected change stops the batch immediately. Recompare before retrying rejected assignments. Locked-socket purchases and node-batch safeguards are unchanged. No live game writes were made during development.


## v0.3.15 — Automatic ordering for Apply all active connectors

The existing **Apply all active connectors** button now plans around the observed server rejection of cards already equipped in another socket. It schedules assignments to free cards first; when a cycle of requested replacements cannot start, it uses an unused, owned, known card temporarily in a requested active socket, then completes that socket's intended assignment. Every temporary placement is listed in the usual confirmation, and the full plan is logged. There is no additional button or setting.

No locked sockets are opened and no other sockets are detached or reset. Duplicate final targets, cards held in sockets outside the eligible plan, and cycles without an available spare are reported instead of forced. All RPCs remain individually checked against the live snapshot, and the batch stops on any failure or cancellation. A temporary card may remain if interrupted; the result identifies it so you can inspect and compare before another attempt. This strategy uses ordinary ConnectNode requests to free cards without relying on an unverified transfer-confirmation RPC. No live writes were performed during development.


## v0.3.16 — Filter out cards without a connector effect

The v0.3.15 transfer test stopped on a three-star normal card. The Global master Card rows contain a skillTreeConnectEffectId on four- and five-star cards, but not on three-star normal cards. Both the ordinary connector preflight and the temporary card selector now require the explicit connector-effect flag already stored in refreshed metadata. A cycle with no usable spare is reported without sending a request. Existing button, locked-socket protection and individually verified writes remain unchanged. No remove-all operation has been added.


## v0.3.17 — Transfer cards from unrequested source sockets

When a requested card is held in an active socket that has no explicit JSON card assignment, Apply all now includes that specific source removal in its confirmed plan, then immediately equips the freed card at the requested destination. It never clears an expressly requested final assignment or resets/purchases sockets. Duplicate final target IDs remain blocked. The removal uses an experimental ConnectNode with empty card_id (not ResetNode). The app verifies that the source card is gone, the source socket remains unlocked, other boards and all balances are unchanged, and only then attempts the destination placement. If rejected or uncertain it stops, with no retry or fallback, and identifies any possibly emptied source. Empty-card RPC acceptance is not yet live verified. The earlier transfer logic for cycles remains unchanged.
