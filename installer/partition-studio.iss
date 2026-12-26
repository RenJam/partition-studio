; Installeur Partition Studio — généré pour Windows x64
#define MyAppName "Partition Studio"
#define MyAppVersion "2.0"
#define MyAppExeName "PartitionStudio.exe"

[Setup]
AppId={{8F4C2A10-9B3E-4D5C-A7F1-2E6D9C0B4A88}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=RenJam
DefaultDirName={autopf}\PartitionStudio
DisableProgramGroupPage=yes
OutputDir=installer
OutputBaseFilename=PartitionStudio-Setup-{#MyAppVersion}
SetupIconFile=..\image\app-icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\PartitionStudio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

