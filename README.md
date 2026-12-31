# msfamilymonitor_killer

Removes `C:\Windows\System32\WpcMon.exe` — the Microsoft Family Safety /
Parental Controls monitoring binary — and keeps it removed across reboots and
Windows Updates.

Windows keeps `WpcMon.exe` owned by TrustedInstaller and holds the image open
through the `WpcMonSvc` service, so an ordinary admin `del` fails. This tool
stops the service, takes ownership, deletes the file, then sets `WpcMonSvc` to
Disabled so nothing tries to launch a binary that is no longer there.

Deletion is layered, so a single failure does not abort the run:

1. Take ownership and delete with admin rights.
2. If that fails, retry under the `TrustedInstaller` token.
3. If that fails, re-launch as SYSTEM through a one-shot task and repeat.

It runs from a logon Scheduled Task as SYSTEM, not the Startup folder, so there
is no UAC prompt at logon.

---

## Requirements

- Windows 10 or 11, 64-bit.
- An admin account.
- Windows PowerShell 5.1 (built in).
- Python 3.9+ and PyInstaller, on the build machine only.

---

## Build

```bat
py -m venv .venv
.venv\Scripts\activate
pip install pyinstaller
pyinstaller --onefile --noconsole --uac-admin --name msfamilymonitor_killer msfamilymonitor_killer.py
```

- `--uac-admin` embeds a `requireAdministrator` manifest, so launching the exe
  manually raises the UAC prompt rather than failing silently.
- `--noconsole` prevents a console window flashing. Errors go to the log and a
  message box.

Output: `dist\msfamilymonitor_killer.exe`.

---

## Install

You need two files side by side in one folder:

```
msfamilymonitor_killer.exe
install.ps1
```

1. Put both in the same folder — for example `%USERPROFILE%\Downloads\mmk`.
2. Unblock the script. Either right-click `install.ps1` → Properties → tick
   **Unblock** → OK, or in PowerShell:
   ```powershell
   Unblock-File .\install.ps1
   ```
3. Open **PowerShell as Administrator** in that folder and run:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
   ```
4. Accept the UAC prompt.

The installer:

- copies the exe to `%LOCALAPPDATA%\Programs\msfamilymonitor_killer`
- adds that folder to your **user** PATH
- registers the logon task, running as SYSTEM with highest privileges
- runs `--check` and prints the result
- warns you if a leftover copy is still in a Startup folder

Use `-SkipPath` or `-SkipTask` to leave out either half.

### About the PATH entry

The PATH addition is convenience only — it lets you type
`msfamilymonitor_killer --check` from any console instead of a full path. The
scheduled task always calls the absolute path, so a broken or truncated PATH
never affects the cleanup itself.

It is written to the **user** PATH, not the system PATH, so it needs no admin
rights of its own and stays out of machine-wide config. If your PATH is already
long, the installer warns; past roughly 2047 characters some legacy tools start
truncating. Remove the entry with `uninstall.ps1` or by hand if that happens.

---

## Verify

Open a **new** console — existing ones keep the old PATH — and run:

```powershell
msfamilymonitor_killer --check
```

Expected output: `target present: False`, `service state: stopped` or
`missing`, `task present: True`. Exit code 0 means clean.

Also confirm by hand:

```bat
dir C:\Windows\System32\WpcMon.exe
sc qc WpcMonSvc
```

`dir` should report File Not Found and `sc qc` should show
`START_TYPE : 4   DISABLED`.

---

## After a Windows Update

**Windows Update can restore `WpcMon.exe`, and so can `sfc /scannow`. After any
update that touches it, you need to restart twice to get rid of the program
again.**

- **First restart** — logon runs the cleanup and deletes the freshly restored
  file. The service may already have been loaded into the session by then, so
  the process can still be resident and parental-controls monitoring can
  briefly come back.
- **Second restart** — with the binary gone and `WpcMonSvc` disabled, the
  service cannot start at all and the machine comes up clean. This is the
  restart that actually gets rid of it.

Do not skip the second restart, and do not judge the result after only one — a
single reboot will look like the tool failed.

Confirm after the second restart with `--check`. If the file survives a third
restart, run the exe manually once and read the log.

---

## Manual install (no installer script)

1. Put `msfamilymonitor_killer.exe` somewhere permanent, e.g.
   `%LOCALAPPDATA%\Programs\msfamilymonitor_killer\`.
2. In an admin prompt, from that folder:
   ```bat
   msfamilymonitor_killer.exe --install
   ```
3. Optionally add the folder to PATH yourself via *System Properties →
   Environment Variables → user Path*.

Do **not** also put the exe in `shell:startup` — the task already covers logon,
and two copies will race each other.

---

## Modes

| Command | Effect |
| --- | --- |
| `msfamilymonitor_killer` | Run the cleanup once |
| `msfamilymonitor_killer --check` | Report state, change nothing |
| `msfamilymonitor_killer --install` | Register the logon task |
| `msfamilymonitor_killer --uninstall` | Remove the logon task |

---

## Uninstall

Open an admin PowerShell and run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\uninstall.ps1
```

It removes the task, the PATH entry, any Startup-folder leftovers and the
installed files.

That leaves `WpcMon.exe` deleted and `WpcMonSvc` Disabled. To bring Family
Safety back:

```bat
sc config WpcMonSvc start= demand
sfc /scannow
```

`sfc` restores `WpcMon.exe` from the component store.

---

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| UAC prompt at every logon | Old Startup-folder copy still present | Delete it; the task does the job without a prompt |
| `--check` not found | PATH not refreshed in this console | Open a new console, or use the full path |
| "Access is denied" in the log | `WpcMonSvc` would not stop | Reboot, then run manually before the service loads |
| Error 5 on `DuplicateTokenEx` | Token opened without `TOKEN_DUPLICATE` | Already fixed; make sure you built the current source |
| File returns after every update | Expected | Restart twice, see above |
| Parental Controls stops working | Intended | Uninstall, see above |

Log: `%USERPROFILE%\wpcmon_del.log`, falling back to
`C:\Windows\Temp\wpcmon_del.log` for SYSTEM runs.

---

## Files

```
msfamilymonitor_killer.py        source
install.ps1                      installer
uninstall.ps1                    uninstaller
README.md                        this file
dist\msfamilymonitor_killer.exe  build output
```

---

## Notes

- The task runs as SYSTEM, so it needs no logged-in user context and shows no
  window. It fires 20 seconds after logon to let the desktop settle.
- `WpcMonSvc` is deliberately left Disabled. Windows will not complain about
  the missing binary, but nothing restores it either.
- The exe is a single-file PyInstaller build, so its filename does not matter;
  renaming it is harmless.
- Unsigned binaries can trip SmartScreen on first manual run. "More info" →
  "Run anyway" clears it permanently for that file.
