[Setup]
AppId={{9879B3DE-6492-4527-80AF-62C7D70D5429}
AppName=Spurwerk
AppVersion={#Version}
AppPublisher=Hawk3388
AppPublisherURL=https://github.com/Hawk3388/Spurwerk
AppUpdatesURL=https://github.com/Hawk3388/Spurwerk/releases/latest
VersionInfoVersion={#Version}.0
DefaultDirName={localappdata}\Programs\Spurwerk
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
DisableDirPage=auto
DisableWelcomePage=no
DisableReadyPage=yes
UninstallDisplayIcon={app}\Spurwerk.exe
SetupIconFile=songstudio.ico
WizardStyle=modern dark
WizardImageFile=medien\session.png
WizardSmallImageFile=medien\session.png
WizardImageStretch=no
WizardImageBackColor=$221C18
OutputBaseFilename=Spurwerk-Setup
Compression=none
CloseApplications=no
RestartApplications=no
SetupMutex=SpurwerkSetup

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Messages]
WelcomeLabel1=Willkommen bei Spurwerk
WelcomeLabel2=Spurwerk {#Version} für Windows x64%n%nNimm Gesang auf, schneide Spuren und stimme deine Stimme auf die Musik ab.%n%nDu installierst Spurwerk für dein Windows-Konto. Künftige Updates findest du unter „Einstellungen“.
FinishedHeadingLabel=Spurwerk ist bereit
FinishedLabel=Du kannst direkt mit einer Aufnahme starten oder ein vorhandenes Projekt öffnen.

[Tasks]
Name: "desktopicon"; Description: "Verknüpfung auf dem Desktop erstellen"; Flags: unchecked

[Files]
Source: "{#Dist}\Spurwerk.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\Schnellstart.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\Spurwerk"; Filename: "{app}\Spurwerk.exe"
Name: "{userdesktop}\Spurwerk"; Filename: "{app}\Spurwerk.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Spurwerk.exe"; Description: "Spurwerk starten"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Spurwerk.exe"; Flags: nowait; Check: IsAppUpdate

[Code]
function IsAppUpdate: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:SPURWERKUPDATE|0}') = '1');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Attempt: Integer;
  Existing: TFileStream;
  ExePath: String;
begin
  Result := '';
  ExePath := ExpandConstant('{app}\Spurwerk.exe');
  if not FileExists(ExePath) then Exit;
  { The one-file launcher releases the executable after the editor exits. }
  for Attempt := 1 to 60 do
  begin
    try
      Existing := TFileStream.Create(ExePath, fmOpenReadWrite or fmShareExclusive);
      Existing.Free;
      Exit;
    except
      if not IsAppUpdate then Break;
      Sleep(250);
    end;
  end;
  Result := 'Schließe alle geöffneten Spurwerk-Fenster und versuche es erneut.';
end;
