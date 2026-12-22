#define FamousGopherName "FamousGopher"
#define FamousGopherId "FamousGopher.Desktop"
#define MyStageDir "..\build\installer"
#define MyIcon "FamousGopher-icon.ico"

[Setup]
AppId={#FamousGopherId}
AppName={#FamousGopherName}
AppVersion={#MyAppVersion}
AppVerName={#FamousGopherName} {#MyAppVersion}
DefaultDirName={localappdata}\Programs\{#FamousGopherName}
DefaultGroupName={#FamousGopherName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
OutputDir=..\dist\installer
OutputBaseFilename=FamousGopher-Windows-x64-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
SetupLogging=yes
ArchiveExtraction=full
SetupIconFile=..\assets\{#MyIcon}
UninstallDisplayIcon={app}\{#MyIcon}

[Files]
Source: "https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg"; DestDir: "{app}\runtime"; DestName: "python.zip"; ExternalSize: 39200793; Hash: "0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8"; Flags: external download extractarchive ignoreversion recursesubdirs createallsubdirs
Source: "{#MyStageDir}\bootstrap.pyz"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#MyStageDir}\requirements.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#MyStageDir}\app-wheel.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\assets\{#MyIcon}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#MyStageDir}\{#MyWheelName}"; DestDir: "{app}"; Flags: ignoreversion; AfterInstall: RunBootstrap('install')

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Icons]
Name: "{autoprograms}\{#FamousGopherName}"; Filename: "{app}\runtime\tools\pythonw.exe"; Parameters: "-I ""{app}\bootstrap.pyz"" run"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyIcon}"; AppUserModelID: "{#FamousGopherId}"; Check: BootstrapSucceeded
Name: "{autodesktop}\{#FamousGopherName}"; Filename: "{app}\runtime\tools\pythonw.exe"; Parameters: "-I ""{app}\bootstrap.pyz"" run"; WorkingDir: "{app}"; IconFilename: "{app}\{#MyIcon}"; AppUserModelID: "{#FamousGopherId}"; Check: BootstrapSucceeded; Tasks: desktopicon

[Run]
Filename: "{app}\runtime\tools\pythonw.exe"; Parameters: "-I ""{app}\bootstrap.pyz"" run"; Description: "{cm:LaunchProgram,{#FamousGopherName}}"; Flags: nowait postinstall skipifsilent; Check: BootstrapSucceeded

[UninstallDelete]
Type: filesandordirs; Name: "{app}\runtime"

[Code]
var
  BootstrapExitCode: Integer;

procedure RunBootstrap(const Action: String);
begin
  if not ExecAndLogOutput(ExpandConstant('{app}\runtime\tools\python.exe'),
    '-I "' + ExpandConstant('{app}\bootstrap.pyz') + '" ' + Action,
    ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, BootstrapExitCode, nil) then
    RaiseException(SysErrorMessage(BootstrapExitCode));
  if BootstrapExitCode <> 0 then
    RaiseException(Format('FamousGopher %s exited with code %d. See the setup log for the original output.', [Action, BootstrapExitCode]));
end;

function BootstrapSucceeded: Boolean;
begin
  Result := BootstrapExitCode = 0;
end;

function GetCustomSetupExitCode: Integer;
begin
  Result := BootstrapExitCode;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and (BootstrapExitCode <> 0) then
  begin
    WizardForm.FinishedHeadingLabel.Caption := 'FamousGopher installation failed';
    WizardForm.FinishedLabel.Caption := 'The application environment could not be installed. See the setup log for details. You can remove the incomplete installation using the uninstaller.';
  end;
end;

function InitializeUninstall: Boolean;
begin
  RunBootstrap('uninstall');
  Result := True;
end;
