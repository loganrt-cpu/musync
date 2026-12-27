; Inno Setup script. Run it through make_installer.ps1, which passes AppVersion.

#define AppName "Musync"
#define AppExe AppName + ".exe"
; What it was called up to 2.1. Those copies update into this one.
#define OldName "RL Music Overlay"

[Setup]
; Identifies the app to Windows. Never change it, or updates install twice.
AppId={{6E0B7C52-3B0B-4B52-9C0E-8D6C1F5A7A21}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppName}
VersionInfoVersion={#AppVersion}
; For this user only, so no administrator prompt.
PrivilegesRequired=lowest
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=Musync-Setup
SetupIconFile=..\build\app.ico
; The privacy policy has to be seen before installing. Updates are silent.
InfoBeforeFile=..\build\before_install.txt
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
#ifdef SignedUninstallerDir
; Signed outside of Inno Setup, see sign.ps1. This covers the copy of itself that an
; installer runs, too.
SignedUninstaller=yes
SignedUninstallerDir={#SignedUninstallerDir}
#endif

[Messages]
WizardInfoBefore=Privacy and license
InfoBeforeLabel=What Musync does with your information, and the license it comes under.

[Tasks]
Name: desktop; Description: "Create a desktop shortcut"
Name: startup; Description: "Start with Windows, in the background"; Flags: unchecked
; The one thing the app does over the internet by itself. Later, it's a setting in the app.
Name: updates; Description: "Update automatically, by asking GitHub for new versions"; Check: NoSettingsYet

[InstallDelete]
; Files of an older version must not linger. Settings are kept elsewhere.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licenses"
Type: files; Name: "{app}\{#OldName}.exe"
Type: files; Name: "{autoprograms}\{#OldName}.lnk"
Type: files; Name: "{autodesktop}\{#OldName}.lnk"
Type: files; Name: "{userstartup}\{#OldName}.lnk"

[Files]
Source: "..\build\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\browser_extension\*"; DestDir: "{app}\browser_extension"; Flags: ignoreversion recursesubdirs
; Which GitHub repo to update from; only builds made there have it.
Source: "..\build\update_source.txt"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
Source: "no_updates.json"; DestDir: "{userappdata}\{#AppName}"; DestName: "config.json"; Tasks: not updates; Check: NoSettingsYet; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktop
Name: "{userstartup}\{#AppName}"; Filename: "{app}\{#AppExe}"; Parameters: "--background"; Tasks: startup

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open {#AppName}"; Flags: nowait postinstall skipifsilent
; After the app has updated itself
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: ReopenAs('window')
Filename: "{app}\{#AppExe}"; Parameters: "--background"; Flags: nowait; Check: ReopenAs('background')

[Code]
function ReopenAs(How: String): Boolean;
begin
  Result := CompareText(ExpandConstant('{param:REOPEN|}'), How) = 0;
end;

{ Whoever has some already, also under the old name, has chosen in the app. }
function NoSettingsYet: Boolean;
begin
  Result := not FileExists(ExpandConstant('{userappdata}\{#AppName}\config.json'))
    and not FileExists(ExpandConstant('{userappdata}\{#AppName}\config.backup.json'))
    and not FileExists(ExpandConstant('{userappdata}\{#OldName}\config.json'));
end;

{ Windows won't open a running program for writing, so this tells when the
  old copy has really gone. }
function ProgramIsFree(Name: String): Boolean;
var
  Stream: TFileStream;
begin
  Result := True;
  if not FileExists(Name) then
    exit;
  try
    Stream := TFileStream.Create(Name, fmOpenReadWrite);
    Stream.Free;
  except
    Result := False;
  end;
end;

{ Asks more than once: a copy that is still starting can't hear the first. }
function CloseProgram(Name: String): Boolean;
var
  Tries, Code: Integer;
begin
  for Tries := 1 to 30 do
  begin
    Result := ProgramIsFree(Name);
    if Result then
      exit;
    Exec(Name, '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Sleep(250);
  end;
end;

function CloseRunningCopy: Boolean;
begin
  Result := CloseProgram(ExpandConstant('{app}\{#AppExe}'))
    and CloseProgram(ExpandConstant('{app}\{#OldName}.exe'));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  { Stops here, with the old version untouched. }
  if not CloseRunningCopy then
    Result := '{#AppName} is still running. Right-click its tray icon, choose Quit, then try again.';
end;

{ Only the files the app makes. }
procedure RemoveSettings(Data: String);
begin
  DeleteFile(Data + '\config.json');
  DeleteFile(Data + '\config.broken.json');
  DeleteFile(Data + '\config.backup.json');
  DeleteFile(Data + '\spotify_token.bin');
  DeleteFile(Data + '\log.txt');
  DelTree(Data + '\updates', True, True, True);
  RemoveDir(Data);
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usUninstall then
    CloseRunningCopy;
  if (Step = usPostUninstall) and DirExists(ExpandConstant('{userappdata}\{#AppName}')) and not UninstallSilent then
    if MsgBox('Also remove your settings and Spotify sign-in?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      RemoveSettings(ExpandConstant('{userappdata}\{#AppName}'));
      RemoveSettings(ExpandConstant('{userappdata}\{#OldName}'));
    end;
end;
