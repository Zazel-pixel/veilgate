; Windows installer. Per user without admin rights by default; an administrator can choose
; "install for all users" in the first dialog, or pass /ALLUSERS on the command line.
;     iscc packaging\windows\veilgate.iss
#define AppVersion GetEnv("VEILGATE_VERSION")

[Setup]
AppId={{6F2B7C1E-6C1B-4E3B-9C55-7E1F8A1D5B21}
AppName=veilgate
AppVersion={#AppVersion}
AppPublisher=veilgate
DefaultDirName={autopf}\veilgate
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
OutputDir=..\..\dist
OutputBaseFilename=veilgate-setup-{#AppVersion}-windows
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ChangesEnvironment=yes
UninstallDisplayName=veilgate
UninstallDisplayIcon={app}\veilgate-server.exe
SetupIconFile=..\..\veilgate\data\veilgate.ico
; The add-on, the shortcuts and the start at login are per user, whoever installs.
UsedUserAreasWarning=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Messages]
fr.FinishedLabelNoIcons=veilgate est installé.%n%nLe bouclier près de l'horloge montre s'il protège : bleu, oui ; gris, non. Windows le range d'abord derrière la flèche ^ : faites-le glisser à côté de l'horloge.%n%nPour ChatGPT, Gemini ou claude.ai : copiez votre texte, Ctrl+Alt+M, collez ; copiez la réponse, Ctrl+Alt+R, collez.%n%nRedémarrez Claude Code et l'application Claude s'ils sont ouverts.
fr.FinishedLabel=veilgate est installé.%n%nLe bouclier près de l'horloge montre s'il protège : bleu, oui ; gris, non. Windows le range d'abord derrière la flèche ^ : faites-le glisser à côté de l'horloge.%n%nPour ChatGPT, Gemini ou claude.ai : copiez votre texte, Ctrl+Alt+M, collez ; copiez la réponse, Ctrl+Alt+R, collez.%n%nRedémarrez Claude Code et l'application Claude s'ils sont ouverts.
en.FinishedLabelNoIcons=veilgate is installed.%n%nThe shield near the clock shows whether it protects: blue, yes; grey, no. Windows first hides it behind the ^ arrow: drag it next to the clock.%n%nFor ChatGPT, Gemini or claude.ai: copy your text, Ctrl+Alt+M, paste; copy the answer, Ctrl+Alt+R, paste.%n%nRestart Claude Code and the Claude app if they are open.
en.FinishedLabel=veilgate is installed.%n%nThe shield near the clock shows whether it protects: blue, yes; grey, no. Windows first hides it behind the ^ arrow: drag it next to the clock.%n%nFor ChatGPT, Gemini or claude.ai: copy your text, Ctrl+Alt+M, paste; copy the answer, Ctrl+Alt+R, paste.%n%nRestart Claude Code and the Claude app if they are open.

[CustomMessages]
fr.TaskAutostart=Démarrer veilgate à l'ouverture de session
en.TaskAutostart=Start veilgate at login
fr.TaskCowork=Outils de fichiers pour Claude Cowork (ils ne protègent qu'une fois ceux de Cowork coupés par l'administrateur)
en.TaskCowork=File tools for Claude Cowork (they protect only once the administrator turns Cowork's own off)
fr.CoworkTitle=Dossier pour Claude Cowork
en.CoworkTitle=Folder for Claude Cowork
fr.CoworkQuestion=Quel dossier Cowork pourra-t-il utiliser ?
en.CoworkQuestion=Which folder may Cowork use?
fr.CoworkText=Les outils de fichiers de veilgate montreront à Claude ce dossier avec les données personnelles masquées. Attention : tant que votre administrateur n'a pas coupé les outils de fichiers propres à Cowork, Cowork peut encore lire ce dossier en clair.
en.CoworkText=veilgate's file tools will show Claude this folder with personal data masked. Warning: until your administrator has turned off Cowork's own file tools, Cowork can still read this folder in clear.
fr.Mask=Masquer le presse-papiers
en.Mask=Mask the clipboard
fr.Restore=Restaurer le presse-papiers
en.Restore=Restore the clipboard
fr.SendMask=veilgate - masquer
en.SendMask=veilgate - mask
fr.SendRestore=veilgate - restaurer
en.SendRestore=veilgate - restore
fr.Configuring=Configuration de veilgate...
en.Configuring=Configuring veilgate...

[Files]
Source: "..\..\dist\frozen\veilgate\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Tasks]
; No "checkedonce": it unticks the box on an upgrade, which would end the start at login.
; The user's own last choice is kept (UsePreviousTasks, on by default).
Name: "autostart"; Description: "{cm:TaskAutostart}"
Name: "cowork"; Description: "{cm:TaskCowork}"; Flags: unchecked

[Icons]
; The icon near the clock shows whether veilgate runs and owns the keyboard shortcuts for any
; web chat (ChatGPT, Gemini, claude.ai): copy, Ctrl+Alt+M, paste into the chat; copy the
; answer, Ctrl+Alt+R, paste it where you need it. "veilgate" in the Start menu brings it back.
; veilgate-server.exe has no console window; results show in a small window.
Name: "{autoprograms}\veilgate\veilgate"; Filename: "{app}\veilgate-server.exe"; Parameters: "tray"
Name: "{autoprograms}\veilgate\{cm:Mask}"; Filename: "{app}\veilgate-server.exe"; Parameters: "clip mask"
Name: "{autoprograms}\veilgate\{cm:Restore}"; Filename: "{app}\veilgate-server.exe"; Parameters: "clip unmask"
; Right-click a file, "Send to": a masked copy appears beside it.
Name: "{usersendto}\{cm:SendMask}"; Filename: "{app}\veilgate-server.exe"; Parameters: "file mask"
Name: "{usersendto}\{cm:SendRestore}"; Filename: "{app}\veilgate-server.exe"; Parameters: "file unmask"

[Registry]
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}"; Check: NeedsAddPath(ExpandConstant('{app}'))

[Run]
Filename: "{app}\veilgate.exe"; Parameters: "{code:SetupArgs}"; Flags: runhidden waituntilterminated; StatusMsg: "{cm:Configuring}"
; Start now rather than at the next sign-in.
Filename: "{app}\veilgate-server.exe"; Parameters: "tray"; Flags: nowait runhidden runasoriginaluser; Tasks: autostart

[UninstallDelete]
; Whatever a process still held when the files were removed, and the session API's secret
; and logs. The dictionary and the settings backups stay.
Type: filesandordirs; Name: "{app}"
Type: files; Name: "{userappdata}\veilgate\token"
Type: files; Name: "{userappdata}\veilgate\veilgate.log*"
Type: files; Name: "{userappdata}\veilgate\veilgate-mcp.log*"
Type: files; Name: "{userappdata}\veilgate\diagnostic.txt"
Type: files; Name: "{userappdata}\veilgate\command.json"

[Code]
var
  CoworkPage: TInputDirWizardPage;

procedure InitializeWizard;
begin
  CoworkPage := CreateInputDirPage(wpSelectTasks,
    CustomMessage('CoworkTitle'), CustomMessage('CoworkQuestion'), CustomMessage('CoworkText'),
    False, '');
  CoworkPage.Add('');
  CoworkPage.Values[0] := ExpandConstant('{userdocs}\Cowork');
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = CoworkPage.ID) and not WizardIsTaskSelected('cowork');
end;

function SetupArgs(Param: String): String;
begin
  Result := 'setup';
  if not WizardIsTaskSelected('autostart') then
    Result := Result + ' --no-autostart';
  if WizardIsTaskSelected('cowork') then
  begin
    ForceDirectories(CoworkPage.Values[0]);
    Result := Result + ' --root "' + CoworkPage.Values[0] + '"';
  end
  else
    Result := Result + ' --no-claude-desktop';
end;

procedure RunVeilgate(Args: String);
var
  ResultCode: Integer;
begin
  if FileExists(ExpandConstant('{app}\veilgate.exe')) then
    Exec(ExpandConstant('{app}\veilgate.exe'), Args, '', SW_HIDE, ewWaitUntilTerminated,
      ResultCode);
end;

// Every veilgate process still running from this copy: the server, and the file tools the
// Claude apps start (`veilgate-server.exe mcp`), which `stop` does not reach. Waits up to
// 5 s for them to exit, then ends the rest, so that no file is locked. Win32_Process gives
// the path whatever the bitness of this (32-bit) installer and of PowerShell.
procedure EndProcesses;
var
  ResultCode: Integer;
  Dir, Script: String;
begin
  Dir := ExpandConstant('{app}\');
  StringChangeEx(Dir, '''', '''''', True);
  Script :=
    '$d = ''' + Dir + '''; ' +
    'function mine { Get-CimInstance Win32_Process | Where-Object { ' +
    '$_.Name -in ''veilgate.exe'', ''veilgate-server.exe'' -and $_.ExecutablePath -and ' +
    '$_.ExecutablePath.StartsWith($d, ''OrdinalIgnoreCase'') } }; ' +
    'for ($i = 0; $i -lt 20 -and (mine); $i++) { Start-Sleep -Milliseconds 250 }; ' +
    'mine | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; ' +
    'for ($i = 0; $i -lt 20 -and (mine); $i++) { Start-Sleep -Milliseconds 250 }';
  Exec('powershell.exe', '-NoProfile -NonInteractive -Command "' + Script + '"', '', SW_HIDE,
    ewWaitUntilTerminated, ResultCode);
end;

// An upgrade stops every veilgate process before replacing its files.
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  RunVeilgate('stop');
  EndProcesses;
  Result := '';
end;

// Take the program folder back out of the user's Path, the rest left exactly as it is.
procedure RemoveFromPath(Dir: String);
var
  Current: String;
  P: Integer;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Current) then
    exit;
  Current := ';' + Current + ';';
  P := Pos(';' + Uppercase(Dir) + ';', Uppercase(Current));
  if P = 0 then
    exit;
  Delete(Current, P, Length(Dir) + 1);
  RegWriteExpandStringValue(HKEY_CURRENT_USER, 'Environment', 'Path',
    Copy(Current, 2, Length(Current) - 2));
end;

// Uninstall: stop the server (so that it writes no new journal), take veilgate out of the
// Claude apps (so that they start no new file tools), then end what still runs.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    RunVeilgate('stop');
    RunVeilgate('setup --remove');
    EndProcesses;
    RemoveFromPath(ExpandConstant('{app}'));
  end;
end;

function NeedsAddPath(Dir: string): Boolean;
var
  Current: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Current) then
  begin
    Result := True;
    exit;
  end;
  Result := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(Current) + ';') = 0;
end;
