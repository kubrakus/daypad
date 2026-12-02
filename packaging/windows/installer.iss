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
UninstallDisplayIcon={app}\Daypad.exe
SetupIconFile=..\..\helpers\daypad.ico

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

[UninstallRun]
; acik Daypad'i kapat: dosyalari kilitli kalmasin
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM Daypad.exe"; Flags: runhidden; RunOnceId: "DaypadKapat"

; Not: Kaldirma uygulama dosyalarini kaldirir. Kullanici dosyalari (Daypad klasoru, notlar, kasa) ASLA silinmez.
; Ayarlar (%APPDATA%\Daypad) icin kaldirici sorar: "Evet" denirse klasor silinmez, Daypad-yedek-<tarih> adiyla
; yanina tasinir; bir sonraki kurulumda karsilama sihirbazi bastan acilir. Varsayilan "Hayir" (ayarlar korunur).

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data, Backup: String;
begin
  if CurUninstallStep <> usPostUninstall then
    exit;
  Data := ExpandConstant('{userappdata}\Daypad');
  if UninstallSilent or not DirExists(Data) then
    exit;
  if MsgBox('Ayarlarını da sıfırlayalım mı?' + #13#10#13#10 +
            'Evet: ayarlar silinmez, "Daypad-yedek-<tarih>" adıyla yanına taşınır. Yeniden kurduğunda karşılama sihirbazı baştan açılır.' + #13#10 +
            'Hayır: ayarların yerinde kalır; yeniden kurduğunda kaldığın yerden devam edersin.' + #13#10#13#10 +
            'Daypad klasöründeki dosyaların, notların ve kasan her iki durumda da olduğu gibi kalır.',
            mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
  begin
    Backup := Data + '-yedek-' + GetDateTimeString('yyyymmdd-hhnnss', #0, #0);
    if not RenameFile(Data, Backup) then
      MsgBox('Ayarlar taşınamadı (Daypad hâlâ açık olabilir). Elle yapmak için: ' + Data + ' klasörünün adını değiştir.', mbError, MB_OK);
  end;
end;
