# Work Anywhere

[简体中文](README.md) · [English](README.en.md) · [日本語](README.ja.md)

Open the coding agent sessions on your server from a phone or desktop browser. Follow progress, answer questions and send the next instruction.

Choose **简体中文**, **English** or **日本語** on the sign-in page or under **Settings → General → Language**. The browser saves your choice and reloads the page. Project names, session titles, messages and code keep their original language.

## Create an account and pair a device

Use [Work Anywhere Connect](docs/CONNECT.md) for a self-service trial. The linked guides are primarily in Chinese.

1. Select **Create account** on the sign-in page or visit `/register` on your Connect site. Follow the prompts to set a password.
2. Select **Add device**. Run the generated command where your agent runs. Use a regular PowerShell window on native Windows (beta) or Bash on Linux, WSL or macOS (beta).
3. Enter the six-digit pairing code from the terminal in your browser. The device connects out to the VPS, so you can leave inbound ports closed. Sign in from your phone or computer.

To try it locally, run these commands from the repository root with Python 3.11 or later.

```bash
python3.11 -m venv .venv-connect
.venv-connect/bin/python -m pip install -r services/connect/requirements.txt
.venv-connect/bin/python scripts/build_connect.py
.venv-connect/bin/python dist/workanywhere-connect/server.py --demo
```

Open `http://127.0.0.1:19770/register`. Local test emails go to `~/.local/share/wa-vps/test-mail.txt`. Production requires HTTPS and outgoing mail. You can mount Connect at `/connect/` on an existing site and reuse its certificate. Deploy `dist/workanywhere-connect.tar.gz`. Never expose the server directory as a static website.

## Updates

In **Settings → Updates**, supported clients check for stable releases, download in the background and install after the current task finishes. Older devices need a one-time installation of an update-capable client. See [automatic updates](docs/AUTOMATIC-UPDATES.md) for publishing, onboarding and recovery.

## Before release

Review the [release scope and known gaps](docs/PRODUCT-READINESS-2026-12-20.md). Follow the [regression checks](docs/RELEASE-CHECKS.md) to run local tests and save results. Use the [controlled publishing process](docs/CLOUD-PUBLISH.md) for releases.

## Quick install for personal use on Linux

Use the regular account you run your agents under. You need Python 3.10 or later and at least one signed-in CLI from Codex, Claude Code or Antigravity (`agy`).

**With the standalone installer**, run this in the project directory on your server.

```bash
bash ~/workanywhere-install.sh
```

**From source**, run this at the repository root.

```bash
bash install.sh --project ~/my-project
```

Replace `~/my-project` with an existing project. Omit the option to use the current directory. Open the one-time sign-in link printed by the installer. On a remote server, follow the SSH forwarding instructions first. The personal edition listens on localhost by default and requires no sudo, Docker, platform account or administrator-assigned port.

Signing in gives access to supported CLI sessions under that system account and lets agents read and write files and run commands. `--project` sets only the default project. Use your own device and keep the link private.

[Installation, mobile access, upgrades and removal](docs/PERSONAL-INSTALL.md)

## Build a distributable installer

```bash
python3.11 scripts/build_installer.py
python3.11 scripts/test_personal_install.py -v
```

Any Python 3.10+ interpreter works. The build produces `dist/workanywhere-install.sh` and `dist/workanywhere-install.sh.sha256`. The installer bundles the mobile workspace, Linux bridge and personal server. Recipients can install without repository access. The package includes readable source code, so check what you intend to distribute. The root `install.sh` requires the source tree.

Once you host the files at a trusted HTTPS location, you can offer a one-line command. Replace the example domain with your own.

```bash
curl -fsSL https://downloads.example.com/workanywhere-install.sh -o workanywhere-install.sh && bash workanywhere-install.sh
```

## Early Voice IDE private beta

Choose a project on your phone, dictate a task, check the transcript and target branch, then confirm to start Codex. Review progress, file changes and test results before deciding what to do next.

Work Anywhere is independent of Daomee (叨咪). Daomee’s source and support conversations stay in the sibling directory `../knowyou`. Its live service runs at `/opt/knowyou`. The Work Anywhere private beta is available at `https://996.oridock.com`.

## Project scope

- **Input** includes transcripts, edited task descriptions and the selected project and branch.
- **Execution** runs Codex in a restricted workspace. Work Anywhere manages start, progress, cancellation, recovery and results.
- **Output** includes on-screen text, a file tree, diffs, test results and decisions for the user. There is no spoken output.
- **Data** uses separate accounts, task records, credentials and runtime directories. Never read or reuse Daomee’s conversation history, trial passcodes or API keys.

See [the product overview](docs/PRODUCT.md) and [architecture](docs/ARCHITECTURE.md) for the initial workflow and technical boundaries.

## Repository layout

- `apps/mobile/` contains the mobile web workspace.
- `apps/ios/` contains the Working 996 Xcode project for iPhone. See the [installation guide](apps/ios/README.md).
- `services/api/` serves projects, tasks and events for the private beta.
- `services/runner/` runs the Codex CLI after confirmation. The adapter has passed offline and live task checks in the cloud.

The original local checkout is `C:\Users\wanli\Documents\ChatGPT\voice-ide`. The cloud source directory is `/opt/voice-ide`.

## License

Original work in this repository is licensed under the [MIT + NO CLAUDE License (MITNC-1.0)](LICENSE). Section 2 excludes Anthropic, PBC and the other parties defined there. Third-party components retain their own licenses.
