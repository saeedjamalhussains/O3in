; Inno Setup script for the O3in Windows installer. scripts/build_app.py passes the
; defines below; per-user install, so no administrator rights are needed.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F3B2A9E-4D1C-4E57-9B0A-03A1B2C3D4E5}
AppName=O3in
AppVersion={#AppVersion}
AppPublisher=O3in contributors
AppPublisherURL=https://github.com/saeedjamalhussains/O3in
DefaultDirName={localappdata}\Programs\O3in
DefaultGroupName=O3in
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename={#OutputName}
SetupIconFile=..\icons\o3in.ico
UninstallDisplayIcon={app}\O3in.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Name and version in the installer's Properties (helps Windows and antivirus tools identify it).
VersionInfoVersion={#AppVersion}
VersionInfoProductName=O3in
VersionInfoDescription=O3in installer
VersionInfoCompany=O3in contributors
VersionInfoCopyright=GPL-3.0-or-later
; Close a running O3in before updating it.
CloseApplications=force
#ifdef SignTool
SignTool={#SignTool}
SignedUninstaller=yes
#endif

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\O3in"; Filename: "{app}\O3in.exe"
Name: "{autodesktop}\O3in"; Filename: "{app}\O3in.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\O3in.exe"; Description: "Open O3in"; Flags: nowait postinstall skipifsilent
; After an in-app update (a silent install), start the new version again.
Filename: "{app}\O3in.exe"; Flags: nowait skipifnotsilent
