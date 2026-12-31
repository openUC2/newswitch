## [2.2.0](https://github.com/openUC2/newswitch/compare/v2.1.0...v2.2.0) (2026-12-31)

### Features

* **backend:** serve the API below /newswitch/api in the container ([9fb4f31](https://github.com/openUC2/newswitch/commit/9fb4f31e920d1aff50651b1ffff67cfd220984a4))

### Bug Fixes

* **deps:** lock uc2_cam_py 4.0.1 from its release wheels ([7d57088](https://github.com/openUC2/newswitch/commit/7d57088eb6ce2d32a4378de7a0697904ca629b5d))
* **docker:** build the image on Python 3.12 ([2a9fd70](https://github.com/openUC2/newswitch/commit/2a9fd7009f233a883a04076b63d87e6e7a23def9))
* **docker:** install ffmpeg for the live view ([450ad23](https://github.com/openUC2/newswitch/commit/450ad23b1bc31c040404bcbc3f781e858a614c32))
* **docker:** keep docker/wheels in git, so the image builds in CI ([4d98417](https://github.com/openUC2/newswitch/commit/4d984176d82ceb99bbc218056e203e1d6ad7a378))
* **docs:** show information at startup ([b2cc2ed](https://github.com/openUC2/newswitch/commit/b2cc2ed10490bf1a5b14b6a70a666235e1426869))

## [2.1.0](https://github.com/openUC2/newswitch/compare/v2.0.0...v2.1.0) (2026-12-18)

### Features

* **uc2_cam_py:** updated to version 4.0.0 ([8bca5fe](https://github.com/openUC2/newswitch/commit/8bca5fe728efe6860401907f2c446f3fcdd79717))

## [2.0.0](https://github.com/openUC2/newswitch/compare/v1.0.2...v2.0.0) (2026-12-18)

### ⚠ BREAKING CHANGES

* newswitch.protocols, newswitch.drivers and newswitch.services
are newswitch.managers.protocols, .drivers and .services, without aliases.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* a factory given to register_driver takes a DriverOptions and
a Context instead of two mappings; the model is register_driver's third
argument.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* NEWSWITCH_CONFIG=instruments/<name> is now configs/<name>,
and predictions.yml of the former format is refused (run just predict).

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* settings.simulate and NEWSWITCH_SIMULATE are gone (run
python -m optismall simulate), and so is the uc2 tool's --simulate.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* the UC2 actions take the board's name, and states are
registered by short names, not class names.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* needs arkitekt 19 and lovekit 7; I420Frame is not in a
lovekit release yet.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* the optics predict from the design alone, not from a simulated sample
* a description's `agent_ui` section is refused: the agent's
bloks are newswitch's own. main_arkitekt.py is app.py, and
create_registry / create_arkitekt_registry are gone. Every action and state
is registered on every microscope.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* werid desigin to become frontendless?
* a published move, swap or tune holds where it is in
`current`, not `value`: a blok binds self.MoveState.moves.stage.z.current.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* each channel is taken on its own clock, and a probe can stream throughout
* an electrode array is a holder, and a probe reads its electrodes
* a probe is any detector of no light; the thermometer is one
* the planner offers a channel per setting of the switches, and sets them
* switches decide which sample a detector sees, and channels carry the swaps that make them
* a stage view shows one sample, picked, and the dual-sample instrument its views
* an instrument may have several samples, each on a stage of its own
* an acquisition keeps a record per detector, along its own axes, placed by its route
* the coordinate graph is mikro's, and a thermometer measures beside the sample
* the stage scene is the sample, placed by the server
* a sample is mounted on a holder, and a well is a place to go
* every pixel is placed on the sample, in one place
* a detector measures the sample along axes, and reads a window of each
* where things are is a graph, and the example it came from is gone
* a sample has depth, a light sheet has two z, and H&E is an instrument
* `truth.yml`'s `filter_wedge_px` names its `variable`.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* the catalog is newswitch@6. Element facts have keys a view can name
(`max_power`, `bit_depth`), and a published unit reads as it should (`µm`).

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* `acquire_multidimensional_acquisition` is `acquire`, taking an `AcquisitionPlan`,
and the `MultidimensionalAcquisitionControl` blok is `AcquisitionControl`. The catalog is
newswitch@5.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* every state and most actions are renamed, slots are gone, and descriptions lose
`parts`, gain `driver:` on actuators and `simulate` in settings. The catalog is newswitch@4.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* LightPathState, the kube models and the KubeStatePanel blok are gone; the catalog
is newswitch@3. Metadata's light_state has elements and edges, and `key` replaces
transformation_hash.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* **backend:** light is counted in photons, from what the description states
* **backend:** a variable states quantities, in any unit of its dimension
* **backend:** a cube's name is an identifier, so that a view can bind it
* scanners, light sheets, FLIM, drives and sample scenarios (checkpoint)
* **backend:** device configurations and base_config.yaml are gone.
NEWSWITCH_CONFIG must name an instrument; the root .env defaults it to
instruments/fake-microscope/microscope.yml.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* /stream/h264/{slot} and /stream/zstd/{slot} are gone; clients use
/stream/frames/{slot} and answer every frame with a message. Serving the app with plain
uvicorn needs --ws-per-message-deflate false.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* **backend:** agent mode needs rekuest server 13, which enforces scopes and the
`rekuest_editor` role on every write.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* **frontend:** the frontend renders blok language v2 only, from the source the
backend serves; it needs the backend of the same release.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* **backend:** a configuration's `ui`/`agent_ui` bloks must be written in blok
language v2; v1 bloks (`@self...`, `context:`) are refused at startup. Agent mode needs
the servers of the rekuest 11 / lovekit 7 wave.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
* **frontend:** bloks are read at run time, with 3D scenes and assets
* move to arkitekt + arkitekt-fastapi
* update with new login

### Features

* a CAN bus monitor, decoding what the Pi sends and the nodes answer ([603e61d](https://github.com/openUC2/newswitch/commit/603e61dc3615b718d29bf07560cce3d16d592d84))
* a debug view of the coordinate systems the microscope runs on ([46a2670](https://github.com/openUC2/newswitch/commit/46a2670e8d630956b71c69b55d3c425660a1e4ab))
* a detector measures the sample along axes, and reads a window of each ([e9068fc](https://github.com/openUC2/newswitch/commit/e9068fcd5324b9f5a5452d45bfe1b4d87959d81c))
* a probe is any detector of no light; the thermometer is one ([5faf9c4](https://github.com/openUC2/newswitch/commit/5faf9c4387d1b2c2b5f92fa87e3843745e8a7280))
* a rig runs as its digital twin, and a stream can carry a test pattern ([f2de608](https://github.com/openUC2/newswitch/commit/f2de608f2a41d239e82af36c60ac3946aacad00f))
* a sample has depth, a light sheet has two z, and H&E is an instrument ([cffe045](https://github.com/openUC2/newswitch/commit/cffe0451a373882e7d890fdc881781efaf742176))
* a sample is mounted on a holder, and a well is a place to go ([5338327](https://github.com/openUC2/newswitch/commit/53383272b2bc8cf294d57801dd8f425cc6cb2518))
* a sequence editor, a timeline whose lanes are the instrument's own (prototype) ([c5244e3](https://github.com/openUC2/newswitch/commit/c5244e3550b4f7f7f351f08dd0e68c46a8b2f247))
* a stage view shows one sample, picked, and the dual-sample instrument its views ([b7f24f5](https://github.com/openUC2/newswitch/commit/b7f24f58ec84ddd4b0f3caa7b972895a0d6750e0))
* acquisitions stream into mikro from a triggered camera ([4db608f](https://github.com/openUC2/newswitch/commit/4db608f3633cdfa243be97fbe5363bf84d475e38))
* add German and English localization ([324f0a7](https://github.com/openUC2/newswitch/commit/324f0a7ac0ad77bcba2c31ffa09a9a8d514eee7f))
* add multi-user accounts and role-based access ([4a57d80](https://github.com/openUC2/newswitch/commit/4a57d806c80882ddd7e3296beb28379181c4d691))
* add UC2 hardware bus with CANopen and UC2-REST transports ([6dbe7c3](https://github.com/openUC2/newswitch/commit/6dbe7c388c2f6d70a6e59a429b5c94f0eeeab23c))
* adding little note to understand optikit integration ([ce2b435](https://github.com/openUC2/newswitch/commit/ce2b43590576c402ef79d0fd30cf26061ee4dcf5))
* **agent:** stage view, faster autofocus, refocus in MDA ([e65a3b9](https://github.com/openUC2/newswitch/commit/e65a3b9e7e3273844eece13fb09dd8ae20a0a188))
* an acquisition can store a pyramid, built natively as it streams ([c72b628](https://github.com/openUC2/newswitch/commit/c72b628a4abc535132a94ef22e00e783e23ea455))
* an acquisition is a plan over variables ([f8e1842](https://github.com/openUC2/newswitch/commit/f8e18423dfff695f0302b829aede19fe44e4ad03))
* an acquisition is planned for one sample, picked first ([b45103f](https://github.com/openUC2/newswitch/commit/b45103f1024029e669f312aaaa6092198dcd99f3))
* an acquisition keeps a record per detector, along its own axes, placed by its route ([c2b2e16](https://github.com/openUC2/newswitch/commit/c2b2e162af625dad615586cf7d7dbc80db4f9290))
* an electrode array is a holder, and a probe reads its electrodes ([41d05b1](https://github.com/openUC2/newswitch/commit/41d05b1f15c8dd541e08cccfe29594e50a2ba747))
* an instrument may have several samples, each on a stage of its own ([598ed74](https://github.com/openUC2/newswitch/commit/598ed74d1e3eb8839f0699f707e2eff4847c35fc))
* arkitekt 18.2, still served through FastAPI ([0cf42b1](https://github.com/openUC2/newswitch/commit/0cf42b1dd8dbe432c3aae573a32d412a65670a36))
* arkitekt 19, an app names its clients and includes its parts ([2f9a42c](https://github.com/openUC2/newswitch/commit/2f9a42c6b83c69fd609c2227310f8696d77d19d2))
* **auth:** back accounts with a SQLite user/role store ([15f031b](https://github.com/openUC2/newswitch/commit/15f031b6c40619798166c5f1774c5ac32fa6ba04))
* **backend:** a camera that is not there is left out, and the rest starts ([30e2ee8](https://github.com/openUC2/newswitch/commit/30e2ee84dbe882c5a91a03366502c4d16ced6050))
* **backend:** a microscope described by an optikit design, and a UI flag ([7d3dfad](https://github.com/openUC2/newswitch/commit/7d3dfadf94d2fa041d91c5d5e8e95b5885b47243))
* **backend:** a microscope is its microscope.yml, on the latest arkitekt ([abaed41](https://github.com/openUC2/newswitch/commit/abaed41a5067b0b7eb009575d10c1472d9a76942))
* **backend:** a route is traced at what its filters pass, whatever is on the sample ([bcb6aec](https://github.com/openUC2/newswitch/commit/bcb6aec56966d41f6a0ecf0c77014a5bf97be1af))
* **backend:** add configurable UC2 stage jog distances ([2bbc4bb](https://github.com/openUC2/newswitch/commit/2bbc4bb68e2a3019706b2f8cda3c88c388f97a08))
* **backend:** arkitekt 11, arkitekt-runtime 7 and arkitekt-spec 6 ([444a476](https://github.com/openUC2/newswitch/commit/444a476322d2c8706a3c2ac6de357c667081045d))
* **backend:** arkitekt 19.8 and mikro 16.1, with a holder slot for the FRAME ([5733178](https://github.com/openUC2/newswitch/commit/5733178e18f6a89aa8156e6744557a3df5a4aa66))
* **backend:** calibrate before acquiring, fluorescence controls built from bloks ([2c55bb7](https://github.com/openUC2/newswitch/commit/2c55bb7b9515bde9ca2eba1ea413e6fef7efd139))
* **backend:** configure UC2 hardware from YAML ([d78df7b](https://github.com/openUC2/newswitch/commit/d78df7b1ffd456031ff70c70c0be9cb01bce63d9))
* **backend:** describe UC2 serial and CANopen device bindings ([e81e7f7](https://github.com/openUC2/newswitch/commit/e81e7f711ab1d25f43d201b131c743745a0bfcee))
* **backend:** fluorescence controls designed around the light ([1d384f0](https://github.com/openUC2/newswitch/commit/1d384f053f04e17753be92688ee7ae0813b866d9))
* **backend:** light is counted in photons, from what the description states ([f157026](https://github.com/openUC2/newswitch/commit/f157026756c85dcbf1e210dc2c085b33c55aedfb))
* **backend:** live view in the design UI, simulated stage at the configured speed ([e987a40](https://github.com/openUC2/newswitch/commit/e987a40a058a2e27ebc5ae1f80b3c1abfc88d344))
* **backend:** logging as on main, configured by sys_config.yaml ([646b169](https://github.com/openUC2/newswitch/commit/646b169065d5d73e114e851154965a1a62e00e4b))
* **backend:** mikro for FastAPI mode, by hand, and in agent mode, provided ([7fb71bc](https://github.com/openUC2/newswitch/commit/7fb71bc54c1af2194f07d81f6b861f903a508938))
* **backend:** share named CAN connections in device configs ([68e752c](https://github.com/openUC2/newswitch/commit/68e752c4528127af49d657f39c069ab43dd90c17))
* **backend:** simplify YAML startup and validate configuration ([b37ff7d](https://github.com/openUC2/newswitch/commit/b37ff7d844070c9ed536fbcb1598e1be72bb6ebe)), closes [#10](https://github.com/openUC2/newswitch/issues/10)
* **backend:** skip cameras that are not available; camTest also opens the first HikRobot camera ([776fe60](https://github.com/openUC2/newswitch/commit/776fe6083cb8f90d9951b9633fcd86ec27169092))
* **backend:** the latest arkitekt stack, bloks in language v2 ([cfe3f62](https://github.com/openUC2/newswitch/commit/cfe3f62444d673c5a1c0b05e50a0e36d7fc91ffa))
* **backend:** the server runs a microscope from its optical elements ([6bc99e8](https://github.com/openUC2/newswitch/commit/6bc99e81e5fe29358ba32c7aba66d454e94216b3))
* **backend:** uc2_cam_py 2.2.2, live images by callback ([6c22f03](https://github.com/openUC2/newswitch/commit/6c22f03c6b298021c098083671c770dff45383ef))
* **camera:** added debug window option and tested camera ([46e7f20](https://github.com/openUC2/newswitch/commit/46e7f20854ca33a830876495d81fa51b1a72dad0))
* channels are named from the light path they take, by rules in channel_names.yml ([3b61294](https://github.com/openUC2/newswitch/commit/3b612942cc0048381b54ea566e0f7675303da963))
* **codegen:** generate the bloks module from /schemas/bloks ([7ab6a68](https://github.com/openUC2/newswitch/commit/7ab6a68badef78d5fb168149bfeb4365cd8f6a94))
* controls cannot be used in the past (replay) ([2449588](https://github.com/openUC2/newswitch/commit/2449588b9ac86e2eb12738d38229fda942d23537))
* delet ebackend journals ([ec03786](https://github.com/openUC2/newswitch/commit/ec03786d9cae2c6e0fd370e23551995ab6041cb3))
* **desgin:** proposal for updated microscope.yaml ([52e21ea](https://github.com/openUC2/newswitch/commit/52e21ea0e6a841e23c11347577f0b29add75e2d8))
* each channel is taken on its own clock, and a probe can stream throughout ([9ffbf7c](https://github.com/openUC2/newswitch/commit/9ffbf7c339650e6fd4fee5a1e5cae92a7a070a42))
* every instrument says how it is wired, and what must fail is tested ([fbe0d20](https://github.com/openUC2/newswitch/commit/fbe0d20f82c69023e8e83b302a11d104f1fc2e01))
* every microscope has a view of its own, and focus has a signal to find ([52d1791](https://github.com/openUC2/newswitch/commit/52d1791252a2c1b7dbc243b205ae6e37a27dcc28))
* every pixel is placed on the sample, in one place ([6eb70ad](https://github.com/openUC2/newswitch/commit/6eb70adb5ce2c87c735248fc63a2ea9070740d0a))
* **frontend:** a clearer live/replay switch ([7978747](https://github.com/openUC2/newswitch/commit/79787477c583b4b9c73329d832e502178ae7ebad))
* **frontend:** bloks are read at run time, with 3D scenes and assets ([48f7b28](https://github.com/openUC2/newswitch/commit/48f7b28b98fa33e03b6e76c2a2f868b764b9b853))
* **frontend:** journal subscription, resumable sessions, journal replay ([278a3d8](https://github.com/openUC2/newswitch/commit/278a3d8cbf864d7de8fee870dc51ea4208f45b31))
* **frontend:** port orkestrator's 3D scene bloks into the blok renderer ([fa8cdb8](https://github.com/openUC2/newswitch/commit/fa8cdb88671e6f0b51d73544d88efda8c1b79b93))
* **frontend:** port the orkestrator blok renderer and render backend bloks ([8a7619b](https://github.com/openUC2/newswitch/commit/8a7619b8b21793504dd3490e2c3db53428d75513))
* **frontend:** the blok renderer speaks blok language v2 ([783b71e](https://github.com/openUC2/newswitch/commit/783b71ec5a5fcbc590a4379151c7ff803130a587))
* instruments nothing was told about run, and what was left over is gone ([a9e8375](https://github.com/openUC2/newswitch/commit/a9e83756218c5e11f7c4ac8a1a69686dc45d1c06))
* johannes-frame homes, knows its holder and calibrates where it sits ([1f65f68](https://github.com/openUC2/newswitch/commit/1f65f6854d7b05680f1b450246847e685b5f2813))
* load microscope setup from NEWSWITCH_CONFIG json files ([15a010a](https://github.com/openUC2/newswitch/commit/15a010ac4d1dbf4138ae6c0cf3d5cc75838b6a43))
* **logging:** manage loggig dst via base-config.yaml ([244fd78](https://github.com/openUC2/newswitch/commit/244fd788c9861970507b0dd4563a5a0735294e04))
* move to arkitekt + arkitekt-fastapi ([5c69bd7](https://github.com/openUC2/newswitch/commit/5c69bd704edb33f9246c20eb7f4240fd2f6fd893))
* newswitch blok catalog and a backend-declared standard UI ([eb615e5](https://github.com/openUC2/newswitch/commit/eb615e5215e63803908b39afee4ec0d59308cecd))
* one static arkitekt app, served as an agent by default ([fee68b9](https://github.com/openUC2/newswitch/commit/fee68b935de02826a4ca0bac4bae2e1f84a9dbef))
* past:, live: and locked: variants for bloks, compiled at run time ([0fc2895](https://github.com/openUC2/newswitch/commit/0fc28959a6533ff4bf49f343a9480c9084134959))
* scanners, light sheets, FLIM, drives and sample scenarios (checkpoint) ([d88ed1e](https://github.com/openUC2/newswitch/commit/d88ed1eda1ec5bc39e7919e89fcfd9541a4e4e07))
* **schema:** added schema for handling devices ([3b6e181](https://github.com/openUC2/newswitch/commit/3b6e181d7ed9abb5a15217d68a4e5347356ea91b))
* simulator and tracing ([8338dfa](https://github.com/openUC2/newswitch/commit/8338dfa1bfb4d6ae512844f7cd786cccc6024c7d))
* states by short names, UC2 boards by name, arkitekt 19.1 ([b74e629](https://github.com/openUC2/newswitch/commit/b74e629ed22cb92f5ff56fac000eb45f40446fc7))
* switches decide which sample a detector sees, and channels carry the swaps that make them ([b9b7842](https://github.com/openUC2/newswitch/commit/b9b784284a145cd6a4f74c956f01fbfb40c01bf8))
* the acquisition planner asks four things, and keeps the rest one click away ([3e13517](https://github.com/openUC2/newswitch/commit/3e135176f9a6fa5ad52d415e7479c34a575c6fd1))
* the coordinate graph is mikro's, and a thermometer measures beside the sample ([9b10cbd](https://github.com/openUC2/newswitch/commit/9b10cbd30585ffd961b81ea18c4a2928f51d79b3))
* the live view compresses its frames ([5f05bfe](https://github.com/openUC2/newswitch/commit/5f05bfee36469591100f3676f33d484f820da3e1))
* the live view sends whole frames over the websocket ([e8fedcf](https://github.com/openUC2/newswitch/commit/e8fedcf5c8c738097d3cf94cccef924d370a0ead))
* the optics predict from the design alone, not from a simulated sample ([3fabac7](https://github.com/openUC2/newswitch/commit/3fabac7181f150582cf010122578f9719fdc4f3c))
* the planner offers a channel per setting of the switches, and sets them ([ee0840e](https://github.com/openUC2/newswitch/commit/ee0840e84e6ae7b8f378828ee3fb78dd88e2dfd9))
* the stage scene is the sample, placed by the server ([24c1f29](https://github.com/openUC2/newswitch/commit/24c1f2900eb608390c696a3f7272d40304dc4afe))
* the UC2 bus says what it runs and keeps its firmware, and johannes-frame is wired ([d99f37d](https://github.com/openUC2/newswitch/commit/d99f37d5b7351df5a5190d61a609807c620ce9e4))
* throttle that board ([1861d93](https://github.com/openUC2/newswitch/commit/1861d9383e6ec1a2bf501d38af214e4a9b80e41e))
* **uc2:** support safe hardware config switching ([99f419b](https://github.com/openUC2/newswitch/commit/99f419bf6918fed1f242785cac436f474d558644))
* update with new login ([ac628b1](https://github.com/openUC2/newswitch/commit/ac628b18f13e6550d9864337b41bca5049820379))
* views in a bottom bar (3D, Stage, Minimal), with live/replay and account ([a101401](https://github.com/openUC2/newswitch/commit/a101401c767bbee2bef6867958cc9b66961d47a4))
* views read what the optics find, and are shared by file ([4607685](https://github.com/openUC2/newswitch/commit/46076857f4418284f519c222461b339be1256498))
* werid desigin to become frontendless? ([2ebdb69](https://github.com/openUC2/newswitch/commit/2ebdb698f68f7e9f260538927a15436d2a00e460))
* what a variable does is found, and there is one way of changing it ([d02c5b7](https://github.com/openUC2/newswitch/commit/d02c5b7cea757121b92385777a9eb39e30aaa231))
* what is calibrated is kept in a store of its own, applied while the design is the same ([5fc6869](https://github.com/openUC2/newswitch/commit/5fc6869947a6cab8afddc9b13b43419003c87c15))
* what the optics find is published, and a light path is the description ([b14d57f](https://github.com/openUC2/newswitch/commit/b14d57fea0d54fdc979b87d3612c85b66f8db994))
* where things are is a graph, and the example it came from is gone ([d9627a1](https://github.com/openUC2/newswitch/commit/d9627a1b3c43e32a679af9facf8ad90002a994a2))

### Bug Fixes

* a channel's depth of field is its own objective's, and a route no switch opens is no sample ([cbac0ed](https://github.com/openUC2/newswitch/commit/cbac0edb81010199eb41cdbad39202603b8371b8))
* a frame far out of focus costs no more than one in focus ([59e7bb6](https://github.com/openUC2/newswitch/commit/59e7bb643bea84b4f2f04abd499f6f00187350ce))
* a frame is not mirrored, and a mounting is one start's, not every start's ([8dee7d4](https://github.com/openUC2/newswitch/commit/8dee7d43001e02ee20bc0dbfbbfb80c1144e4db9))
* a live view that is behind leaves the detectors to whoever waits for them ([d3bf523](https://github.com/openUC2/newswitch/commit/d3bf523b2b5c599405be37633a8ab4247b7523ea))
* a record is placed as its channel sets its detector, from the first position on ([2412dc7](https://github.com/openUC2/newswitch/commit/2412dc7ff61a22b339b075ec3c18af01107edc2f))
* a serial port that is no file is opened as stated; Windows paths rooted at a drive stay ([14d4994](https://github.com/openUC2/newswitch/commit/14d4994c0c4dfee13c8a96240ab13e8e0d9a5557))
* a thermometer goes to mikro as a scalar dataset at its point ([7bcd2ee](https://github.com/openUC2/newswitch/commit/7bcd2eebd095122c89709910dff29f7c1b00ec43))
* add "env based port" strategy ([60d5de3](https://github.com/openUC2/newswitch/commit/60d5de3f4960702561e1f7add6b0e48a40ebce23))
* an MDA of both samples lights both, and stage control says whose stage ([4e43eb6](https://github.com/openUC2/newswitch/commit/4e43eb6f71012adaebe99dbecb83a423fa1beb0f))
* **auth:** add missing sqlite3 import and session-table migration ([8b75846](https://github.com/openUC2/newswitch/commit/8b75846941186f0a3bc1e68f593d9b60327f7253))
* **backend:** a light path's calibration is found by what the optics do to a pixel ([aaf9a48](https://github.com/openUC2/newswitch/commit/aaf9a4849d049fa802060121696c4924d402aab3))
* **backend:** agent mode starts, lovekit stream gets rgba from uc2_cam_py  -- NOT FINALLY TESTED ([43a9855](https://github.com/openUC2/newswitch/commit/43a98550f0d13713d6f7318ac481194528d53e57))
* **backend:** calibrate to a fraction of a pixel, with a move sized to the frame ([013afa1](https://github.com/openUC2/newswitch/commit/013afa18a5768caba8bff78afa40f528f70cba38))
* **backend:** depend on websockets so uvicorn serves websockets ([337e5e1](https://github.com/openUC2/newswitch/commit/337e5e188267c896fae0f3a253eb1cb8a65fae39))
* **backend:** every plane of a stack is checked against its travel ([cb66649](https://github.com/openUC2/newswitch/commit/cb66649f558881c850c332e1c0b600367d4fb5ea))
* **backend:** isolate mixed transport status and add Pi CAN LED profile ([c78e0fd](https://github.com/openUC2/newswitch/commit/c78e0fd71ff07250e1f2fdac1855ce7ac6e2c6c2))
* **backend:** isolate mixed transport status and add Pi CAN LED profile ([#9](https://github.com/openUC2/newswitch/issues/9)) ([534cd0e](https://github.com/openUC2/newswitch/commit/534cd0ec073f3318c5df85067fbfce66a1bb3be8))
* **backend:** lovekit 7.1 stream declarations, arkitekt 19.2 ([a700262](https://github.com/openUC2/newswitch/commit/a70026227e165de03ebd37fe74b997e3be5f8a44))
* **backend:** over serial an axis homes, and a silent board is no position 0 ([55af516](https://github.com/openUC2/newswitch/commit/55af516c986422f0620514a8d631422e6b04d09f))
* **backend:** record session_expired audit events on TTL expiry ([d3a90b3](https://github.com/openUC2/newswitch/commit/d3a90b3749a1be0f3c879a506906b5bbe77c1ba1))
* **ci:** install the conventionalcommits preset the release config names ([0c60fa7](https://github.com/openUC2/newswitch/commit/0c60fa7a3d7dd6a8dacf5d1b834952b80cee01b6))
* **ci:** pin semantic-release plugin versions ([2692c24](https://github.com/openUC2/newswitch/commit/2692c24f1757b5b94492bd6dd9e6f290aaf29efb))
* **config.py:** fixed _REPO_ROOT for correctly accessing env ([cfff15c](https://github.com/openUC2/newswitch/commit/cfff15c3791006060a2fc7ce238d0755148453c8))
* **deps:** update rekuest-next for deterministic generation ([cb36f9a](https://github.com/openUC2/newswitch/commit/cb36f9ac766fdd94971c7716870f90e31760da68))
* **design:** coloured model parts, stage travel within the design's range ([9f3c948](https://github.com/openUC2/newswitch/commit/9f3c94897f7aa3846838f0d07124fd1883df533c))
* **detecors:** detectors accept now 3 dim arrays ([a28e997](https://github.com/openUC2/newswitch/commit/a28e9970be0b6f966eb961bb520ac33722cca7e9))
* **docker:** exclude local build artifacts ([198ce28](https://github.com/openUC2/newswitch/commit/198ce28db873f1179c5e2a52462802ba58ea48d3))
* **docker:** include UC2 hardware dependencies ([67765f8](https://github.com/openUC2/newswitch/commit/67765f855f1d63d0392cc59c09794896a063a5a2))
* **docker:** install C++ compiler for ARM builds ([321f56a](https://github.com/openUC2/newswitch/commit/321f56acfdffdd15c9cb8c0bf8c5e568e5c1d8e4))
* **encoders:** live view should now work, but bad ([6343890](https://github.com/openUC2/newswitch/commit/6343890e82e1fff8981de582b30ac5ee945b35af))
* **exptime:** frontend now  uses ms ([3e47e63](https://github.com/openUC2/newswitch/commit/3e47e63d440400b44546fdc4d9ec3e4371cf94e9))
* **file:** deleted uc2_detecor ([95abe7a](https://github.com/openUC2/newswitch/commit/95abe7aefedfa2d8ce86cec5e0c1515f3baa21de))
* **frontend:** a blok opened inside another renders; acquire image at the stage ([41d06e9](https://github.com/openUC2/newswitch/commit/41d06e94ee143dab29a345b66008a6b053e5c2ea))
* **frontend:** a slider bound to the app's state can be dragged ([74ddebb](https://github.com/openUC2/newswitch/commit/74ddebbf72242a5c4d31865f842144892f8c737a))
* **frontend:** bind resolved identity to auth token ([906a2a3](https://github.com/openUC2/newswitch/commit/906a2a3c8c3a57ad01aa5c87b24a0fc4c3fb4466))
* **frontend:** bloks find the app's states by the short names the backend publishes ([c6b8d39](https://github.com/openUC2/newswitch/commit/c6b8d3939bcd28f67992844b7eda2e000b942859))
* **frontend:** clear stale identity when the auth token is cleared ([eb08f7d](https://github.com/openUC2/newswitch/commit/eb08f7dda248870ba0c25867361aba37f0bd0b6c))
* **frontend:** stabilize generated schema snapshots ([da169d5](https://github.com/openUC2/newswitch/commit/da169d5078ecb0c4ffe3a401135325441ec6a41f))
* **frontend:** treat null admin role as loading, not unauthorized ([f199d3e](https://github.com/openUC2/newswitch/commit/f199d3e29df95de7ae61550919cd405c25b35ff5))
* **frontend:** types, generated hooks, catalog and end-to-end tests pass again ([dcc9328](https://github.com/openUC2/newswitch/commit/dcc93287774e681bdc3e97c58b37a19d53701763))
* **frontendvideo:** now scalable ([818d239](https://github.com/openUC2/newswitch/commit/818d239e3856576059244e2d91c98b4d2bec8934))
* **gitignore:** for previous commit ([afeb053](https://github.com/openUC2/newswitch/commit/afeb053bab334ce9c8a5db92867e5e52ba6aa4c5))
* **microscope yaml:** removed my_dichroic_axes ([b7513ff](https://github.com/openUC2/newswitch/commit/b7513ffc0f047cde3c75aebf36f031cda447324c))
* **microscope_yaml:** added axes ([a7a2705](https://github.com/openUC2/newswitch/commit/a7a270565159e118531f586320c532eef6d6b173))
* **microscopeyaml:** adherese to ej's proposals. todo: tree for boards ([c9209f0](https://github.com/openUC2/newswitch/commit/c9209f011a678fc1a37e7d8c748a37a83854b471))
* **proposal_mic:** updated proposal_microscope.yaml ([9b3266a](https://github.com/openUC2/newswitch/commit/9b3266a6087c463ac4e43fa32c0b9172ecb6178b))
* **pyver:** pinned python version to 3.12 ([9e9739c](https://github.com/openUC2/newswitch/commit/9e9739c56632d53a18694236b52cb51442f7c209))
* **rename:** renamed uc2_detectormanager ([753dbc7](https://github.com/openUC2/newswitch/commit/753dbc776966f7c34e2b1a7dba44b3f347a7ed5e))
* **sample:** new config example (connection separted from devices) ([b5b9a91](https://github.com/openUC2/newswitch/commit/b5b9a919b1e9172246e9bc2f7f09abe903b31c1b))
* **schema:** fixed ruff errors in the schemas ([7784bc0](https://github.com/openUC2/newswitch/commit/7784bc0de909047db3780543380d8a29084e2213))
* **setttings:** fixed to avoid linter errors in vs code ([0317774](https://github.com/openUC2/newswitch/commit/0317774289565edbb9e12aa0750f84a019a856af))
* source PATH in lefthook hooks so GUI commits find uv and yarn ([f57c452](https://github.com/openUC2/newswitch/commit/f57c4527da3c88093382a9ccfddf9fe9e91b7148))
* the backend passes on Linux, macOS and Windows, without the camera extra ([860f539](https://github.com/openUC2/newswitch/commit/860f5395e6758118cd2c0a1a7d1ed58c9216e167))
* the calibrated badge says what holds now, and the scene shows every path ([417a725](https://github.com/openUC2/newswitch/commit/417a725ad40c5d698cdbd060ac8034fabf0f4d2f))
* **uc2_cam_py:** tested the last fix (to 1.0.1) of uc2_cam _py ([77aefcf](https://github.com/openUC2/newswitch/commit/77aefcf9aad035281a1276551253bd9e8d46c99d))
* **validation:** fixed some small pylance error ([941b4d6](https://github.com/openUC2/newswitch/commit/941b4d6ec9ad170f998a2fb14968d3285b352ba2))
* what was claimed about simulating and locking is what happens ([3d4178a](https://github.com/openUC2/newswitch/commit/3d4178a49981e986ef2f9c6e289823e5658cf7a9))
* with the camera off, no image is asked of the thermometer ([b1c5354](https://github.com/openUC2/newswitch/commit/b1c53546a6d002fa6360d76b49b05b3002bbc2b5))

### Code Refactoring

* **backend:** a cube's name is an identifier, so that a view can bind it ([ae1c7bd](https://github.com/openUC2/newswitch/commit/ae1c7bd818615d03b67d8ef42a8633e93e6904c8))
* **backend:** a variable states quantities, in any unit of its dimension ([cc94497](https://github.com/openUC2/newswitch/commit/cc94497f4d071c29f856ddd0542e00b56b60fbe5))
* newswitch reads predictions.yml and no longer simulates ([aabf826](https://github.com/openUC2/newswitch/commit/aabf8263d021717a8f9bfa059bcd2b38ccd6bc45))
* predictions by light path, and the instruments in configs/ ([a840c23](https://github.com/openUC2/newswitch/commit/a840c2357a7c608d9decce155b82428d2aec332c))
* protocols, drivers and services are in managers ([9cb6c5b](https://github.com/openUC2/newswitch/commit/9cb6c5b7c31bea3b0ba7629448e5874284cc2921))
* what comes in is pydantic models, validated where it comes in ([7d1b0b1](https://github.com/openUC2/newswitch/commit/7d1b0b161de86bdcd7cd1a48804635ab075f7103))

## [1.0.2](https://github.com/jhnnsrs/newswitch-mono/compare/v1.0.1...v1.0.2) (2026-07-13)

## [1.0.1](https://github.com/jhnnsrs/newswitch-mono/compare/v1.0.0...v1.0.1) (2026-07-13)

## 1.0.0 (2026-07-13)

# CHANGELOG


## v0.10.0 (2026-05-27)

### Features

- Add new rekuest
  ([`56cc28c`](https://github.com/jhnnsrs/newswitch-py/commit/56cc28cfe1f4d9581b78dd2ded3a87053e609eef))


## v0.9.6 (2026-04-02)


## v0.9.5 (2026-03-09)

### Bug Fixes

- Add no context but context
  ([`d459792`](https://github.com/jhnnsrs/newswitch-py/commit/d459792ce150eaf414d6a363f82b4168c9b641e6))


## v0.9.4 (2026-03-09)

### Bug Fixes

- Update so model serialization is no longer a problem
  ([`d2014d0`](https://github.com/jhnnsrs/newswitch-py/commit/d2014d0da855ffe7f020ebd9e011e327e9161daf))


## v0.9.3 (2026-03-09)

### Bug Fixes

- Add expanse manager
  ([`5c486a1`](https://github.com/jhnnsrs/newswitch-py/commit/5c486a1b8939bb9f5b2a570f68e0b8af369c1be9))

- Add metadata manager
  ([`56a2e3c`](https://github.com/jhnnsrs/newswitch-py/commit/56a2e3c680e2ad7c70842c1a063735de41e4ade7))

- More and more
  ([`2cc7fcd`](https://github.com/jhnnsrs/newswitch-py/commit/2cc7fcd259f15c67db208118e95efeca8ca8f05c))

- More little shit
  ([`cff303d`](https://github.com/jhnnsrs/newswitch-py/commit/cff303dfc9662d127f3968ae2c2d224ff0adc8c3))

- Refactor
  ([`cf647ea`](https://github.com/jhnnsrs/newswitch-py/commit/cf647ea92135aba4d0ca27b6588dd295a9a7ef2b))

- Stuf
  ([`b308d75`](https://github.com/jhnnsrs/newswitch-py/commit/b308d7516d52e8c9bf533b0fd7c54e19940512f0))

- Tests some little things
  ([`514dd9a`](https://github.com/jhnnsrs/newswitch-py/commit/514dd9a9cbca671523bd59b69ff56994ee9f9594))

- Trying to make stuff happen
  ([`47c6b15`](https://github.com/jhnnsrs/newswitch-py/commit/47c6b15e31805083c705cb2ea6e2ba1864ef75db))

- Updatet to latest
  ([`30961f3`](https://github.com/jhnnsrs/newswitch-py/commit/30961f318157cf406210d90621e3b81185a16120))


## v0.9.2 (2026-02-11)


## v0.9.1 (2026-02-10)

### Bug Fixes

- Fix tests
  ([`1bda28d`](https://github.com/jhnnsrs/newswitch-py/commit/1bda28d01eec73024b58aff13e74aae9ea383931))


## v0.9.0 (2026-02-10)

### Bug Fixes

- Remove unnecessary tests
  ([`36f3bf6`](https://github.com/jhnnsrs/newswitch-py/commit/36f3bf64d2bc0dd4becf2bb50be31d0522bda173))

### Features

- Add openuc2
  ([`146da62`](https://github.com/jhnnsrs/newswitch-py/commit/146da62ecb1788227877e956dbb91654975b2145))


## v0.8.0 (2026-02-10)

### Bug Fixes

- Fartcase
  ([`a00ee8f`](https://github.com/jhnnsrs/newswitch-py/commit/a00ee8fcfd4d46002659e228fa726c4677c8265f))

- Its good now
  ([`ee792df`](https://github.com/jhnnsrs/newswitch-py/commit/ee792dfd39a27ab762b907ebb0466e0c136dc994))

### Features

- Multidimensionsal
  ([`7bc1f6d`](https://github.com/jhnnsrs/newswitch-py/commit/7bc1f6ded549d47e072a2e79cf9b53377a80eff7))


## v0.7.0 (2026-02-08)

### Bug Fixes

- More stuff
  ([`e2cb720`](https://github.com/jhnnsrs/newswitch-py/commit/e2cb72010600921351faddcdeb2a75e7ffbb55f6))

- Updates
  ([`04488bd`](https://github.com/jhnnsrs/newswitch-py/commit/04488bd93b8313469239375ea6e38f7b5a70afdf))

### Features

- A bit more
  ([`d8d8688`](https://github.com/jhnnsrs/newswitch-py/commit/d8d868896aa820f8021a9d11b85c14210b1c8c2e))

- Add routines
  ([`6982ce6`](https://github.com/jhnnsrs/newswitch-py/commit/6982ce6b2bfb3f873bd1a47a860510734b0eb3c2))


## v0.6.0 (2026-02-07)

### Features

- Adding in affine matrix
  ([`778cb77`](https://github.com/jhnnsrs/newswitch-py/commit/778cb772da2303d65de667822560d4cd1eb97878))

- The acquire multidimensional
  ([`22969ca`](https://github.com/jhnnsrs/newswitch-py/commit/22969ca936172f04db0315be2d8372c9a133f6c3))


## v0.5.2 (2026-02-02)

### Bug Fixes

- Set itensity
  ([`100d386`](https://github.com/jhnnsrs/newswitch-py/commit/100d38696457dbd9cb2aac5c1f0dc99e6120f011))


## v0.5.1 (2026-02-01)


## v0.5.0 (2026-02-01)

### Bug Fixes

- Linted and ruffed
  ([`b222a0b`](https://github.com/jhnnsrs/newswitch-py/commit/b222a0b6e39a2657ce5a73bd56d308e113da398d))

- With working fixes
  ([`08f7746`](https://github.com/jhnnsrs/newswitch-py/commit/08f77466fb17f5c0e9520c4f9850a5c309e70a1e))


## v0.4.0 (2026-02-01)

### Features

- Fix more
  ([`a7dd2a7`](https://github.com/jhnnsrs/newswitch-py/commit/a7dd2a77bf801055d54b774677e21e6643aa49a1))


## v0.3.1 (2026-02-01)

### Features

- More tests
  ([`3ddbd2e`](https://github.com/jhnnsrs/newswitch-py/commit/3ddbd2e0d63e34f4b4e989ca34678d125fd26f23))


## v0.3.0 (2026-02-01)

### Bug Fixes

- Add iomanager
  ([`5cc2907`](https://github.com/jhnnsrs/newswitch-py/commit/5cc2907542b1be16e77ec61a2b02619971cbe26d))


## v0.2.2 (2026-02-01)

### Features

- Fix
  ([`aa3bd26`](https://github.com/jhnnsrs/newswitch-py/commit/aa3bd26ceb8ef6227ede792d0a7db0ff111cbebb))


## v0.2.1 (2026-01-31)

### Bug Fixes

- Rekeust update
  ([`e4bf80c`](https://github.com/jhnnsrs/newswitch-py/commit/e4bf80cfe1bed96c6ecaf0a95cffa32f9d9c1b4a))


## v0.2.0 (2026-01-31)

### Bug Fixes

- Add readme
  ([`df92926`](https://github.com/jhnnsrs/newswitch-py/commit/df9292668208a1d26403a039d7f7d8a0d3d0c8ac))

### Features

- Update
  ([`6fc8a07`](https://github.com/jhnnsrs/newswitch-py/commit/6fc8a073f21b964ba2b4b0666376e8e89bd750d9))


## v0.1.0 (2026-01-28)

### Features

- Initial commit
  ([`36cc9ee`](https://github.com/jhnnsrs/newswitch-py/commit/36cc9eef10b7dfb3cc516223676537bc0322d1f8))
