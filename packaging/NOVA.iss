; Inno Setup 6 script for NOVA. Build with:  ISCC.exe packaging\NOVA.iss  (build_windows.bat does this)
; Not compiled in the development environment (Linux). See TEST_REPORT.md.
#ifndef MyAppVersion
  #define MyAppVersion "6.0.4"
#endif
#define MyAppName "NOVA"

[Setup]
AppId={{B7E1C0A4-5C0D-4E3B-9A57-2F6C1D8E4A11}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=NOVA
DefaultDirName={localappdata}\Programs\NOVA
DefaultGroupName=NOVA
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\release
OutputBaseFilename=NOVA-Setup
SetupIconFile=..\assets\icons\nova.ico
UninstallDisplayIcon={app}\NOVA.exe
UninstallDisplayName=NOVA
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startupicon"; Description: "Start NOVA in the tray when I sign in to Windows"; GroupDescription: "Optional:"; Flags: unchecked

[Files]
Source: "..\dist\NOVA\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\NOVA"; Filename: "{app}\NOVA.exe"
Name: "{autodesktop}\NOVA"; Filename: "{app}\NOVA.exe"; Tasks: desktopicon

[Registry]
; HKCU only, removed automatically on uninstall. Can also be switched off from NOVA's menu or Task Manager > Startup.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "NOVA"; ValueData: """{app}\NOVA.exe"" --background"; Flags: uninsdeletevalue; Tasks: startupicon

[Run]
Filename: "{app}\NOVA.exe"; Description: "Launch NOVA"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\NOVA');
    if DirExists(DataDir) then
    begin
      if MsgBox('Also delete your NOVA settings, memory, logs and .env file?' + #13#10 + DataDir,
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
    end;
  end;
end;
