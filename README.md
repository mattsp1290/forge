# Birbforge

Birbforge is a React Native workspace for a Birbforge server. Use the same five screens on a phone or in a browser.

- **Factory** shows the selected machine's runtime and verification queue. Open a goal workflow here to send a goal, answer a decision, or continue it from another device.
- **Projects** reads the gateway's Beans hub. Create a `bn` project and link its GitHub repositories.
- **Crew** manages agent profiles, their instructions, and their assigned projects.
- **Chat** pins the Chief of Staff above your other conversations. Ask the chief about the factory or start a thread with a crew agent. Local inspection works without a live provider.
- **Settings** manages machine connections, server-side secrets, theme, and text size.

On a phone, connect to the server's private network, open **Settings**, and enter its HTTPS URL and owner credential. The public mobile app ships with an empty server field. In a browser, open the gateway's own address. The app remembers machine profiles on the device and keeps the owner credential in memory.

- [Run the disposable development proof](docs/development.md).
- [Prepare private phone access](docs/private-phone-access.md).
- [Verify on Mac and iPhone](docs/mac-iphone-verification.md).
- [Read the authenticated action contract](docs/action-contract.md).
- [Check milestone acceptance and review gates](docs/evidence/acceptance.md).
- [Open the existing dark documentation site](docs/index.html).

The implementation is under `app` and `server`. `scripts/verify` exercises the
shared action and Linux browser with disposable Temporal, PostgreSQL, generated
test credentials, and an explicitly selected fixture Beans hub. It never reads
the private hub. Credentials, fixture logs, host configuration, and screenshots
stay outside Git. Authentication and permission changes require human review
before merge.
