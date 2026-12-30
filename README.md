# msfamilymonitor_killer

Removes `C:\Windows\System32\WpcMon.exe` — the Microsoft Family Safety /
Parental Controls monitoring binary — by running the delete as
`NT SERVICE\TrustedInstaller` at logon.

Windows keeps `WpcMon.exe` owned by TrustedInstaller and holds the image open
through the `WpcMonSvc` service, so an ordinary admin `del` fails. This tool
stops the service, borrows the token from the TrustedInstaller service
process, deletes the file with full ownership rights, and then sets
`WpcMonSvc` to Disabled so nothing tries to launch a binary that is no longer
there.

---

## What it does, step by step

1. Elevates itself through UAC if not already running as admin.
2. Exits immediately if `WpcMon.exe` is already gone (idempotent — safe to
   run on every logon).
3. Stops `WpcMonSvc` and kills any surviving `WpcMon.exe` image.
4. Starts the `TrustedInstaller` service and duplicates its process token.
5. Runs `cmd.exe /c "cd /d C:\Windows\System32 && del /f /q WpcMon.exe"`
   under that token.
6. If the file survives, retries with `takeown` + `icacls` as
   TrustedInstaller.
7. Sets `WpcMonSvc` to Disabled and verifies the file is gone.

Everything is logged to `%USERPROFILE%\wpcmon_del.log`, falling back to
`C:\Windows\Temp\wpcmon_del.log`.

---

## Requirements

- Windows 10 or 11, 64-bit.
- Python 3.9+ to build (only needed on the build machine).
- PyInstaller.
- An admin account. The finished exe must run elevated.

---

## Build

```bat
py -m venv .venv
.venv\Scripts\activate
pip install pyinstaller
pyinstaller --onefile --noconsole --uac-admin --name msfamilymonitor_killer msfamilymonitor_killer.py
```

- `--uac-admin` embeds a `requireAdministrator` manifest, so launching the exe
  raises the UAC prompt rather than failing silently.
- `--noconsole` prevents a console window flashing at every logon. Errors are
  shown in a message box and written to the log instead.

The finished binary is `dist\msfamilymonitor_killer.exe`.

---

## Install

1. Press `Win+R`, type `shell:startup`, press Enter.
   - For every account on the machine, use `shell:common startup` instead.
2. Copy `msfamilymonitor_killer.exe` into the folder that opens. A shortcut is
   fine and keeps the folder tidy.
3. Sign out and back in. Accept the UAC prompt once.
4. Confirm removal:

```bat
dir C:\Windows\System32\WpcMon.exe
sc qc WpcMonSvc
```

The `dir` should report File Not Found and `sc qc` should show
`START_TYPE : 4   DISABLED`.

You can also use this optional one liner:
```bat
$p="$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\msfamilymonitor_killer.exe"; Invoke-WebRequest "https://github.com/webbrowser11/microsoft-family-windows-killer/raw/refs/heads/main/msfamilymonitor_killer.exe" -OutFile $p; Unblock-File $p
```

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

Do not skip the second restart, and do not judge the result after only one —
a single reboot will look like the tool failed.

You can confirm after the second restart with the `dir` and `sc qc` commands
above. If the file reappears a third time, run the exe manually once and check
the log.

---

## Reverting

```bat
sc config WpcMonSvc start= demand
sfc /scannow
```

`sfc` restores `WpcMon.exe` from the component store. Remove the exe from the
startup folder afterwards or it will delete the file again at next logon.

To restore the file without `sfc`, copy it from
`C:\Windows\WinSxS\...\WpcMon.exe` (search the WinSxS tree for the filename),
then `takeown` the copy into place as TrustedInstaller.

---

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Nothing happens at logon | UAC prompt dismissed, or exe not elevated | Run it manually and accept the prompt; confirm the manifest with `--uac-admin` |
| "Access is denied" in the log | `WpcMonSvc` would not stop | Reboot, then run manually before the service loads |
| File returns after every update | Expected | Restart twice, see above |
| Parental Controls stops working | Intended | Revert (see above) if you need it |

Log: `%USERPROFILE%\wpcmon_del.log`

---

## Files

```
msfamilymonitor_killer.py            source
README.md                            this file
dist\msfamilymonitor_killer.exe      build output — this is what you install
```

---

## Notes

- The startup folder entry raises a UAC prompt on every logon. If that is
  unwanted, register a logon Scheduled Task with "Run with highest privileges"
  instead; it runs silently. The startup folder is not required for the tool to
  work, only for it to run automatically.
- `WpcMonSvc` is deliberately left Disabled. Windows will not complain about
  the missing binary, but nothing restores it either.
