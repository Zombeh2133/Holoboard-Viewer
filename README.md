# Holoboard JSON Uploader — proof of concept

Accepts the Hoshidori `holodori-node-profiles` version 1 export directly, including multiple profiles, character ID keys, `selectedNodeIds` arrays and `connectCards` socket-to-card mappings. No artwork or visual board rendering.

Run `Setup.bat` if dependencies are not installed; run `Start.bat`. Open the JSON, select a profile and region, close the game, and compare with your own Steam account. Select one eligible changed connector and confirm the experimental write. The app reads fresh account data immediately before writing, checks the account and selected change, sends one ConnectNode request, then reads back live state. No automatic write retries. An uncertain outcome requires a fresh comparison.

This prototype does not buy/reset nodes, remove omitted connectors, move cards equipped on another socket, or guess unknown card aliases. Four known summer aliases (Koyori, Polka, Kobo and Baelz) are mapped to their actual game IDs using the matching live export and public master data. Mapped cards must still be owned and pass every live validation. Node differences are shown for planning only. The root socket S-001 may be absent from selectedNodeIds; the app checks actual live release/connection data instead. No personal JSON file or account token is committed. Only use with your own account; unofficial API access may violate the game's terms. Live write compatibility has not been tested.

Sources: [SkillTree RPC schema](https://github.com/HolodoriDB/holodori-app-protos/blob/main/global/protobufs/rpc/api/skill_tree.gen.proto), [profile exporter client](https://github.com/HolodoriDB/holodori-profile-export).
