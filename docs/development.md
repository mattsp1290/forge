# Run a disposable workspace

Use this Linux machine's existing Docker, Git, uv, bn 0.3.0, curl, ripgrep,
sha256sum, OpenSSL CLI, and Python prerequisites. No OS package installation is part of setup.
All runtime listeners bind to loopback. Do not use the private Beans hub.

1. Run `scripts/setup` to restore the locked repository JavaScript dependencies.
2. Run `scripts/dependency` to extract the exact pinned Birbcrew commit into a
   new temporary directory and run its documented setup. Set `BIRBCREW_SOURCE`
   only to an existing source checkout containing that commit. The default is
   `../birbcrew`. This reads the producer without changing it or merging a branch.
3. Run `scripts/npm run export:web`.
4. Run `scripts/dev` and keep it running while either client is in use.
5. Read the generated `.local/session.json` privately. Enter only its owner
   credential under **Settings** at `http://127.0.0.1:8787`. Select **Connect machine**.
6. Use **Projects** to group repositories, then create and assign an agent in **Crew**. Open **Chat** to inspect the factory or start a conversation. For the durable goal fixture, open **Factory**, select **New conversation**, and send a goal. On a second device, connect to the same machine and enter the identity under **Factory**.
7. Stop the launcher with Ctrl-C. It stops only its own processes and disposable
   container. Its fixture directory remains outside Git for inspection.

The launcher reuses Birbcrew's `Proof.boot` and `FixtureHub` helpers. It disables
only the producer's interruption failpoint before starting the UI conversations.
It uses deterministic TestModel fixtures and makes no live model calls. It
retains the producer's Temporal workflow, PostgreSQL store, AG-UI encoder, and
Beans context boundary. It is a development launcher, not a scheduler.

`.local/session.json`, all fixture credentials, service configuration, logs, and
screenshots stay private. The directory is ignored by Git. Treat its credentials
as disposable local fixture secrets. Do not publish the raw producer fixture
folder. No credential belongs in an EXPO_PUBLIC variable.

## Run a persistent workspace on a private server

On the server, use Node 22.23.3, install the locked JavaScript dependencies, and export the web app. Supply the existing Birbcrew producer URL and gateway credentials in an owner-readable JSON file outside the web export. The file has the same shape as the disposable launcher's `clients.json`: a loopback HTTP `url`, a `tokens` map with an `owner` entry of at least 32 characters, and an optional loopback `verificationUrl`. The owner credential must match the producer. The workspace routes accept the owner entry.

Set these variables for the gateway process. Choose durable paths outside the checkout and web export for a persistent installation.

| Variable | Purpose |
| --- | --- |
| `BIRBFORGE_CLIENT_CONFIG` | Path to the private gateway configuration file. |
| `BIRBFORGE_WORKSPACE_DIR` | Directory for the crew roster, chat database, and named secrets. Defaults to a directory named `workspace` beside the private configuration file. Protect its backups like the credentials themselves. |
| `BIRBFORGE_BEANS_HUB` | Absolute path to the Beans hub clone you want to manage. The gateway runs the installed `bn` executable and commits project changes locally. Sync the clone using your normal Beans workflow. |
| `BIRBFORGE_CHAT_PYTHON` | Path to the Python interpreter with the pinned Birbcrew runtime installed. The disposable launcher sets this for local inspection. |
| `BIRBFORGE_CHAT_ATTESTATION` | Optional path to the current Birbcrew provider attestation for live model calls. Set it together with the Python interpreter. Configure `OPENCODE_GO_API_KEY` in **Settings → Machine secrets**. |
| `BIRBFORGE_PROXY_CONFIG` | Optional private proxy configuration for the HTTPS origin your mobile devices can reach. |

Start the gateway from the repository root with `scripts/npm run gateway`. Use one gateway process per workspace directory. Both its loopback and private proxy listeners share the same workspace. A persistent path retains chats, crew, and secrets when you restart the process. The disposable `scripts/dev` launcher creates a fresh workspace and hub on each run.

On the phone, join the server's network and enter its HTTPS origin in **Settings**. The app uses the device's existing NetBird connection. For an explicitly configured local build, supply `EXPO_PUBLIC_BIRBFORGE_URL` when launching Expo. Expo embeds this value in the client bundle. Leave the variable unset for a public build. In a browser, sign in at the gateway's own origin.

**Machine secrets** lists names. Owners can set, replace, and remove a value. The gateway keeps values in owner-only files on the server. Chat passes the provider credential to the live provider adapter. Other saved names are available for server-side integration.

## Exercise the checks

With `scripts/dev` running, run the following commands in another shell.

```sh
scripts/npm exec expo install -- --check
scripts/npm run check
scripts/npm test
BIRBFORGE_CHROMIUM=/path/to/existing/chrome .local/bin/node scripts/browser-check.mjs
scripts/npm run export:native
scripts/npm run export:web
.local/bin/node docs/build.mjs
python3 docs/check.py
```

The browser check requires an existing authorized Chromium installation.
It does not download a browser or install operating-system dependencies.
It writes a private screenshot and a redacted transition report.

The ARM64 Linux host cannot run the dependency's x86-64 Linux Hermes compiler.
`export:native` therefore uses `--no-bytecode` and verifies JavaScript bundles
only. It does not build or run an iOS or Android app. On an authorized native
machine with Node and the matching toolchain already installed, restore this
repository with `npm ci` and run `npx expo start --localhost`. The Linux
extracted Node binary is not a Mac toolchain. Use the local signed native-build route in [Mac and iPhone verification](mac-iphone-verification.md).
Do not assume App Store Expo Go supports SDK 55. Do not install a
simulator, change account settings, or open a network listener to complete this
handoff. The native crypto and streaming adapters still require execution there.

A physical phone and Mac need existing authorized private connectivity to this
loopback development service. This session found no such destination. Configure
no new tunnel, route, public listener, identity provider, or infrastructure as
part of this proof. Target acceptance remains open until an authorized path and
native target are available.

## Version selection

The lockfile is authoritative. The exercised versions are Expo 55.0.32,
React and React DOM 19.2.0, React Native 0.83.10, React Native Web 0.21.4,
Expo Crypto 55.0.19, and AG-UI client/core 1.0.4. The setup extracts Node 22.23.3
from the same digest-pinned Node image selected by the producer setup.
The producer pins Python 3.13.12, Pydantic AI 2.66.0, Temporal SDK 1.35.0,
Temporal CLI 1.10.0, and PostgreSQL 17.6. Dependency setup never changes the
producer checkout or global Node/model settings.

Expo's documented streaming fetch entry point supports the selected adapter.
[Expo SDK 55 fetch documentation](https://docs.expo.dev/versions/v55.0.0/sdk/expo/).
The stock CopilotKit component path was evaluated against its own native
interface documentation and installed-registry metadata.
[CopilotKit native useAgent](https://docs.copilotkit.ai/reference/react-native/hooks/useAgent).

For a complete disposable run, set `BIRBFORGE_CHROMIUM` to the existing binary
and run `scripts/verify` with no other Birbforge launcher active. The command
starts and cleans up its own runtime. A second launcher refuses an existing
session file. If a launcher was killed without cleanup, inspect its processes
before removing a stale private session file.

The current gateway accepts only Host `127.0.0.1` with an optional port.
A remote target requires an already authorized forward that presents that host.
A NetBird address used directly as the endpoint will be rejected. On a physical
phone, `127.0.0.1` names the phone itself. These constraints are deliberate for
this local proof and do not establish usable private device connectivity.


An optional exact-authority loopback backend for the existing private HTTPS
service is described in [private phone access](private-phone-access.md).
It uses the same generated credentials, producer, and actions. The automated TLS
proxy is a fixture only. No test CA is installed in OS or phone trust.
