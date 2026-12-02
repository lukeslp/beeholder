# Third-party sources and artifacts

Original research notes and local helpers are Copyright 2026 Luke Steuber, MIT.
Amazon and Bee are third-party trademarks. This is an independent project.

| Included source | Pinned revision | License | Local scope |
|---|---|---|---|
| [FreeBee](https://github.com/lucataco/beefree) | `c2ec7628bd3d2ffb3cb3ad9761bec44c5bc743f8` | MIT, original notice retained | 16 unmodified Mac source/test/documentation files under `upstream/beefree/` |
| [Release the Bee](https://github.com/pablo-collantes/Release-the-Bee) | `2cf054485c2b59e735cf82bb79ca6b54ee65047a` | MIT, Pablo Collantes | 12 unmodified receiver/test/protocol/guard/license files under `upstream/release-the-bee/` |

Each snapshot has a `SOURCE_MANIFEST.json` with exact upstream Git blob SHA-1,
SHA-256 and byte count. The FreeBee Python environment and `uv.lock` are local
additions, not upstream files. Other prior art is linked in [sources](docs/SOURCES.md),
not silently incorporated.

The composition in `src/freebee/` uses those pinned modules. The current owned
Beeholder app lives under `android/`; its attributed `collector-core` extraction
records upstream lineage in `android/collector-core/SOURCE_MANIFEST.json` and
packages the retained MIT notice. `tools/build_beeholder.py` verifies that source.
The earlier RTB Android source is obtained separately by `tools/build_android.py`;
its adaptation is kept in
`patches/release-the-bee/freebee-debug-bridge.patch` and never applied to the tracked
snapshot. It includes the encrypted outbox, authenticated status/control, independent
ACK tracking, retiring-link ownership and recorder-finality checks, as well as the
debug-only, DUMP-protected setup bridge. The patch retains upstream licensing.
The historical v7 adaptation is integrated as `b56b364` from `785fadb`; the earlier
v6 source remains recorded at `6612251` and in its numbered patch.
Dependency versions are pinned in the root `uv.lock`; model weights are downloaded
separately and not redistributed in this repository.

The [Dick Tracy phone adapter](patches/dick-tracy-watch/README.md) applies
`bee-owner-review.patch` to the MIT Dick Tracy `06d5502` source kit, archive SHA-256
`42e0c48658f5d172a12a8a9034b59b26d561b4369fefcdc035833da859a62c71`.
The original archive and working source remain private. The builder checks all
242 expected files against that archive plus the declared patch; the original
Pebble source, binary and wire protocol remain unchanged. The original
[MIT notice](patches/dick-tracy-watch/LICENSE) is retained and added to the APK as
an asset. Other kit dependencies keep their own licenses. Its provenance distinguishes
MIT original Signal Station contributions from inherited GPL application code;
this adaptation copies no additional Signal Station implementation. The tracked
patch and reproducible build helper do not redistribute the source archive or APK.

Official Android APKs, disassembly, firmware binaries, phone diagnostic captures,
audio, device keys, and recovery material are **not distributed**. Firmware
metadata and descriptions of observed behavior are research findings, not an
Amazon firmware license. The local MIT license does not relicense third-party
artifacts. To reproduce the analysis, obtain the official app on your own device.

The synthetic interface preview uses full-severity color simulation matrices from
Machado, Oliveira and Fernandes (2009),
[doi:10.1109/TVCG.2009.113](https://doi.org/10.1109/TVCG.2009.113), as tabulated in
[Colorspacious](https://github.com/njsmith/colorspacious/blob/master/colorspacious/cvd.py)
(Git blob `80e089af7f8fa46cf2e5ad1ce19578c830dfa246`). The source credits Nathaniel
Smith, 2015; the [Colorspacious MIT notice](src/freebee/colorspacious-LICENSE.txt)
is retained in the package. No Colorspacious runtime dependency is added.
