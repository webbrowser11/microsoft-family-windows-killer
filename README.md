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

Repository: <https://github.com/webbrowser11/microsoft-family-windows-killer>

---

## Requirements

- Windows 10 or 11, 64-bit.
- An admin account.
- Windows PowerShell 5.1 (built in), run from a **normal terminal**, not the ISE.
- Python 3.9+ and PyInstaller, on the build machine only.

---

## Install

Open **PowerShell as Administrator** and run this block:

```powershell
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$u = 'https://github.com/webbrowser11/microsoft-family-windows-killer/raw/refs/heads/main/install.ps1'
$s = Join-Path $env:TEMP 'mmk_install.ps1'
$txt = ((New-Object Net.WebClient).DownloadString($u)) -replace '[^\x00-\x7F]', '-'
[IO.File]::WriteAllText($s, $txt, (New-Object Text.UTF8Encoding $true))
$errs = $null
[void][System.Management.Automation.Language.Parser]::ParseFile($s, [ref]$null, [ref]$errs)
if ($errs) { $errs | Select-Object -First 3 | Format-List } else { powershell -NoProfile -ExecutionPolicy Bypass -File $s }
```

The script downloads the current `msfm_killer.exe` itself, so nothing has to be
fetched by hand. It then:

1. Downloads to `%TEMP%` and validates the file.
2. Installs it to `%LOCALAPPDATA%\Programs\msfamilymonitor_killer`.
3. Adds that folder to your **user** PATH.
4. Registers the logon task, running as SYSTEM with highest privileges.
5. Runs `--check` and prints the result.
6. Warns about any leftover Startup-folder copy, then deletes the download.

The downloaded file is validated before it is ever executed:

- must be at least 1 MB (an HTML error page is a few KB)
- must begin with the `MZ` DOS header, i.e. actually be a PE binary
- its SHA-256 is printed so you can compare it against a known build
- its Authenticode status is reported (expected: `NotSigned`)

The mark-of-the-web is stripped from the installed copy, so manual runs do not
trip SmartScreen.

### Why the download block looks like that

Three things bite here and the block defends against all of them:

- **Encoding.** PowerShell 5.1 reads `.ps1` files as ANSI without a BOM, so a
  stray UTF-8 em dash breaks string terminators and the whole script fails to
  parse. The `-replace` strips non-ASCII and the UTF-8 BOM forces correct
  decoding either way.
- **Stale CDN.** GitHub's raw host caches bodies for minutes, so a plain
  re-download can hand you a superseded file.
- **Truncated or wrong body.** The parser gate means a bad download reports
  itself instead of executing half a script.

`Invoke-WebRequest -OutFile` also works while the source stays ASCII. The block
above is the safe form regardless.

### Run it as a file, not through `iex`

`... | Invoke-Expression` looks tempting, but `$PSCommandPath` is empty under
`iex`, which breaks both self-elevation and the "exe-next-to-the-script"
shortcut. The block above avoids it; the script throws a clear error if you
pipe it anyway.

### Pinning a build

Pass a hash and any drift aborts before installation:

```powershell
... -File $s -Sha256 001B2828495C5EF534CBA3C9B3C2718D3E1E6C72BA6C8F439CF9787797CD4E76
```

### Offline

If you already have the binary, skip the download entirely:

```powershell
... -File $s -LocalExe .\msfm_killer.exe
```

### Choosing the download location

Default is `%TEMP%`, which is then cleaned up. To keep the file, for example on
the Desktop:

```powershell
... -File $s -DownloadDir "$env:USERPROFILE\Desktop" -KeepDownload
```

The Desktop copy is redundant once installed — the exe lives on PATH — but it is
a handy spare.

### About the PATH entry

PATH is convenience only: it lets you type `msfamilymonitor_killer --check` from
any console instead of a full path. The scheduled task always calls the absolute
path, so a broken or truncated PATH never affects the cleanup.

It is written to the **user** PATH, not the system PATH, so it needs no extra
rights and stays out of machine-wide config. If your PATH is already long the
installer warns; past roughly 2047 characters some legacy tools truncate.
`uninstall.ps1` removes it again.

---

## Calling the exe

The build is `--noconsole`, which makes it a **GUI-subsystem** binary. That has
one consequence worth knowing: PowerShell's `&` call operator does not wait for
GUI-subsystem processes and never sets `$LASTEXITCODE`, so this silently
misfires:

```powershell
& msfamilymonitor_killer --install
if ($LASTEXITCODE -ne 0) { ... }   # $LASTEXITCODE is empty here
```

Use `Start-Process -Wait -PassThru` instead. It waits, and gives you a real exit
code:

```powershell
$exe = "$env:LOCALAPPDATA\Programs\msfamilymonitor_killer\msfamilymonitor_killer.exe"
$p = Start-Process $exe -ArgumentList '--install' -NoNewWindow -Wait -PassThru
$p.ExitCode
```

`-NoNewWindow` keeps console output visible, which needs a real console host —
so do this from a normal terminal, not the ISE.

---

## Verify

Open a **new** console — existing ones keep the old PATH — and run:

```powershell
Start-Process "$env:LOCALAPPDATA\Programs\msfamilymonitor_killer\msfamilymonitor_killer.exe" `
    -ArgumentList '--check' -NoNewWindow -Wait
```

Expected: `target present: False`, `service state: stopped` or `missing`,
`task present: True`. Exit code 0 means clean.

By hand:

```bat
dir C:\Windows\System32\WpcMon.exe
sc.exe qc WpcMonSvc
```

`dir` should report File Not Found and `sc.exe qc WpcMonSvc` should show
`START_TYPE : 4   DISABLED`.

---

## After a Windows Update

**Windows Update can restore `WpcMon.exe`, and so can `sfc /scannow`. After any
update that touches it, you need to restart twice to get rid of the program
again.**

- **First restart** — logon runs the cleanup and deletes the freshly restored
  file. The service may already have been loaded into the session by then, so
  the process can still be resident and parental-controls monitoring can briefly
  come back.
- **Second restart** — with the binary gone and `WpcMonSvc` disabled, the
  service cannot start at all and the machine comes up clean. This is the
  restart that actually gets rid of it.

Do not skip the second restart, and do not judge the result after only one — a
single reboot will look like the tool failed.

Confirm after the second restart with `--check`. If the file survives a third
restart, run the exe manually once and read the log.

---

## Manual install

No installer script, no download:

1. Put `msfm_killer.exe` somewhere permanent, e.g.
   `%LOCALAPPDATA%\Programs\msfamilymonitor_killer\msfamilymonitor_killer.exe`.
2. In an admin prompt, from that folder:
   ```powershell
   $p = Start-Process .\msfamilymonitor_killer.exe -ArgumentList '--install' -NoNewWindow -Wait -PassThru
   $p.ExitCode
   ```
3. Optionally add the folder to PATH yourself via *System Properties →
   Environment Variables → user Path*.

Do **not** also put the exe in `shell:startup` — the task already covers logon
and two copies will race.

---

## Modes

| Command | Effect |
| --- | --- |
| `msfamilymonitor_killer` | Run the cleanup once |
| `msfamilymonitor_killer --check` | Report state, change nothing |
| `msfamilymonitor_killer --install` | Register the logon task |
| `msfamilymonitor_killer --uninstall` | Remove the logon task |

All four are GUI-subsystem calls — see [Calling the exe](#calling-the-exe).

---

## Uninstall

```powershell
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$u = 'https://github.com/webbrowser11/microsoft-family-windows-killer/raw/refs/heads/main/uninstall.ps1'
$s = Join-Path $env:TEMP 'mmk_uninstall.ps1'
$txt = ((New-Object Net.WebClient).DownloadString($u)) -replace '[^\x00-\x7F]', '-'
[IO.File]::WriteAllText($s, $txt, (New-Object Text.UTF8Encoding $true))
powershell -NoProfile -ExecutionPolicy Bypass -File $s
```

Removes the task, the PATH entry, Startup-folder leftovers and the installed
files.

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
| `Unexpected token` / `missing the terminator` | Script saved or served with non-ASCII bytes | Re-run the install block; it strips and BOMs |
| Download parses fine but is stale | GitHub raw CDN cache | Append `?cb=$(Get-Random)` to the URL |
| `Task registration failed (exit )` | Empty `$LASTEXITCODE` from `&` on a GUI-subsystem exe | Use `Start-Process -Wait -PassThru` |
| Nothing visible from `--check` | `Start-Process` without `-NoNewWindow` | Add `-NoNewWindow`; avoid the ISE |
| `File does not start with MZ` | Repo path or branch changed, 404 served as HTML | Check the URL in a browser |
| `only N bytes` | Same as above | Same |
| `Hash mismatch` | Upstream rebuilt, or a tampered mirror | Confirm the new hash, or drop `-Sha256` |
| `Url must be https` | Downgraded the scheme | Use the `https://` URL |
| UAC prompt at every logon | Old Startup-folder copy still present | Delete it; the task needs no prompt |
| `--check` not found | PATH not refreshed in this console | Open a new console, or use the full path |
| "Access is denied" in the log | `WpcMonSvc` would not stop | Reboot, then run manually before the service loads |
| File returns after every update | Expected | Restart twice, see above |
| Parental Controls stops working | Intended | Uninstall, see above |

Log: `%USERPROFILE%\wpcmon_del.log`, falling back to
`C:\Windows\Temp\wpcmon_del.log` for SYSTEM runs.

---

## Build

```bat
py -m venv .venv
.venv\Scripts\activate
pip install pyinstaller
pyinstaller --onefile --noconsole --uac-admin --name msfamilymonitor_killer msfamilymonitor_killer.py
```

- `--uac-admin` embeds a `requireAdministrator` manifest, so a manual launch
  raises the UAC prompt rather than failing silently.
- `--noconsole` prevents a console flash; errors go to the log and a dialog. It
  also makes the binary GUI-subsystem, which is why callers must use
  `Start-Process -Wait`.

The repo's published binary is `msfm_killer.exe`, built from the same source.

### Contributing

Keep `.ps1` files **pure ASCII**. PowerShell 5.1 parses them as ANSI without a
BOM, so a single UTF-8 em dash breaks string terminators. If you need a non-ASCII
character, save with a UTF-8 BOM instead and accept that it must never be
stripped.

---

## Files

```
msfamilymonitor_killer.py   source
install.ps1                 installer (downloads, validates, installs)
uninstall.ps1               uninstaller
README.md                   this file
```

The installer works standalone — no local exe required.

---

## Notes

- The task runs as SYSTEM, so it needs no logged-in user context and shows no
  window. It fires 20 seconds after logon to let the desktop settle.
- `WpcMonSvc` is deliberately left Disabled. Windows will not complain about the
  missing binary, but nothing restores it either.
- The exe is a single-file PyInstaller build, so its filename does not matter;
  renaming it is harmless.
- Both scripts are unsigned. `-ExecutionPolicy Bypass` covers policy blocks; a
  Constrained Language or AppLocker policy can still interfere.
- A hard-coded URL means a renamed repo or changed branch breaks installs until
  the script is updated. `-LocalExe` is the escape hatch.
