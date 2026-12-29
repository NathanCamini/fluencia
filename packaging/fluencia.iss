; iscc /DVersion=1.0.0 packaging\fluencia.iss
#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{6C0B2B0E-7E0B-4B57-9C57-6B7E1F6B2A11}
AppName=Fluencia
AppVersion={#Version}
AppPublisher=Nathan Camini
DefaultDirName={localappdata}\Programs\Fluencia
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
CloseApplications=force
RestartApplications=no
SetupIconFile=fluencia.ico
UninstallDisplayIcon={app}\Fluencia.exe
OutputDir=..\dist
OutputBaseFilename=Fluencia-Instalador
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktop"; Description: "Criar um ícone na Área de Trabalho"
Name: "startup"; Description: "Abrir junto com o Windows"; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
; Atalhos das versões em que o nome tinha acento
Type: files; Name: "{userprograms}\Flu*ncia.lnk"
Type: files; Name: "{userdesktop}\Flu*ncia.lnk"
Type: files; Name: "{userstartup}\Flu*ncia.lnk"

[Files]
Source: "..\dist\Fluencia\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\Fluencia"; Filename: "{app}\Fluencia.exe"
Name: "{userdesktop}\Fluencia"; Filename: "{app}\Fluencia.exe"; Tasks: desktop
Name: "{userstartup}\Fluencia"; Filename: "{app}\Fluencia.exe"; Tasks: startup

[Run]
Filename: "{app}\Fluencia.exe"; Description: "Abrir o Fluencia"; Flags: nowait postinstall skipifsilent
; Atualização pelo próprio app: reabre sem perguntar
Filename: "{app}\Fluencia.exe"; Flags: nowait; Check: IsUpdate

[Code]
function IsUpdate: Boolean;
begin
  Result := ExpandConstant('{param:update|0}') = '1';
end;
