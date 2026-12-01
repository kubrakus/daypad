; Daypad Windows kurulumu (Inno Setup). Yonetici izni istemez: kullanicinin kendi klasorune kurulur.
#define AppVersion GetEnv("DAYPAD_VERSION")
#if AppVersion == ""
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6B0F3C5E-2D7A-4E61-9B7C-DA79AD0A1E01}
AppName=Daypad
AppVersion={#AppVersion}
AppPublisher=Kübra Kuş
AppPublisherURL=https://github.com/kubrakus/daypad
DefaultDirName={localappdata}\Programs\Daypad
DefaultGroupName=Daypad
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputDir=Output
OutputBaseFilename=Daypad-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\..\LICENSE
UninstallDisplayName=Daypad

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "startup"; Description: "Oturum açılışında başlat"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\..\dist\Daypad\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\Daypad"; Filename: "{app}\Daypad.exe"
Name: "{userdesktop}\Daypad"; Filename: "{app}\Daypad.exe"; Tasks: desktopicon
Name: "{userstartup}\Daypad"; Filename: "{app}\Daypad.exe"; Tasks: startup

[Run]
Filename: "{app}\Daypad.exe"; Description: "{cm:LaunchProgram,Daypad}"; Flags: nowait postinstall skipifsilent

; Not: Kaldirma yalnizca uygulama dosyalarini kaldirir. Kullanici verileri (%APPDATA%\Daypad, ~/Daypad, kasa)
; ASLA silinmez; kullanici isterse kendisi siler.
