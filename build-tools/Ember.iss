; Ember Windows installer (Inno Setup). Installs for the current user only: no admin rights, nothing outside the user's own folders.
; Inside: the program, the voice (Kokoro) and the listening model (Parakeet). The thinking model is NOT bundled: hard tasks use the
; user's own Claude key, or an optional offline model the user downloads from Ember's settings.
; No personal data is packaged. One file, under GitHub's 2 GB release limit.
; Build: ISCC /DFULL Ember.iss    (without /DFULL it builds a tiny test installer with the same screens)

#define UP GetEnv("USERPROFILE")
[Setup]
AppName=Ember
AppVersion=0.1
AppPublisher=Ember
DefaultDirName={localappdata}\Programs\Ember
DefaultGroupName=Ember
PrivilegesRequired=lowest
#ifdef FULL
OutputDir=..\installer
ExtraDiskSpaceRequired=500000000
#else
OutputDir=..\installer-test
#endif
OutputBaseFilename=Ember-Setup
Compression=lzma2/fast
SolidCompression=no
DisableWelcomePage=no
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
UninstallDisplayName=Ember
SetupIconFile=ember.ico
UninstallDisplayIcon={app}\Ember.exe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
WizardSizePercent=130,130

[Messages]
WizardInstalling=Getting Ember ready
InstallingLabel=Setting up her voice and her ears. This takes a minute.
FinishedHeadingLabel=Ember is ready
FinishedLabelNoIcons=Say "Hey Ember" any time. For hard tasks, add your Claude key in her settings.
FinishedLabel=Say "Hey Ember" any time. For hard tasks, add your Claude key in her settings.

[Files]
Source: "..\Modelfile.glide"; DestDir: "{app}"; Flags: ignoreversion
Source: "stage\*.bmp"; DestDir: "{tmp}"; Flags: dontcopy
#ifdef FULL
Source: "..\dist\Ember\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "..\freefall\clients\target\release\freefall-windows.exe"; DestDir: "{app}\_internal"; Flags: ignoreversion
; the voice
Source: "..\kokoro-model\kokoro-v1.0.onnx"; DestDir: "{localappdata}\Ember\kokoro-model"; Flags: ignoreversion nocompression
Source: "..\kokoro-model\voices-v1.0.bin"; DestDir: "{localappdata}\Ember\kokoro-model"; Flags: ignoreversion nocompression
; the listening model
Source: "{#UP}\.freefall\models\parakeet-tdt-0.6b-v3-int8\*"; DestDir: "{%USERPROFILE}\.freefall\models\parakeet-tdt-0.6b-v3-int8"; Flags: ignoreversion nocompression
#endif

[Icons]
Name: "{group}\Ember"; Filename: "{app}\Ember.exe"; IconFilename: "{app}\Ember.exe"
Name: "{autodesktop}\Ember"; Filename: "{app}\Ember.exe"; IconFilename: "{app}\Ember.exe"

[Run]
#ifdef FULL
Filename: "{app}\Ember.exe"; Description: "Start Ember now"; Flags: nowait postinstall skipifsilent
#endif

[Code]
const
  Ink = $0F0507;      // #07050f, the page colour (BGR)
  Ember = $7E3FFF;    // #ff3f7e, the Install button's pink (BGR)
  Soft = $B8B0C9;     // quiet text
  IntroN = 132;       // frames in the intro (20 a second)
  IntroFps = 20;
  LoopN = 40;         // frames in the loop that plays while she waits for the click

var
  Front, Back: TBitmapImage;
  GoBtn, QuitBtn: TPanel;
  Played, Ready: Boolean;
  LoopNo: Integer;
  TimerId, StartId: LongWord;

function SetTimer(hWnd: LongWord; nIDEvent, uElapse: LongWord; lpTimerFunc: LongWord): LongWord; external 'SetTimer@user32.dll stdcall';
function KillTimer(hWnd: LongWord; uIDEvent: LongWord): LongWord; external 'KillTimer@user32.dll stdcall';
function GetTickCount: LongWord; external 'GetTickCount@kernel32.dll stdcall';


{ Two stacked images take turns: the next frame is loaded into the one behind, then brought to the front.
  Nothing is erased in between, so there is no flicker. }
procedure ShowFrame(Name: String);
var
  Tmp: TBitmapImage;
begin
  ExtractTemporaryFile(Name);
  Back.Bitmap.LoadFromFile(ExpandConstant('{tmp}\') + Name);
  Back.BringToFront;
  Tmp := Front;
  Front := Back;
  Back := Tmp;
end;

function OnInstall: Boolean; forward;

procedure Tick(H, Msg, Id, Time: LongWord);
begin
  if Ready then
  begin
    if OnInstall then Front.Cursor := crHand else Front.Cursor := crDefault;

  end;
end;

procedure GoClick(Sender: TObject);
begin
  if WizardForm.NextButton.Enabled then
    WizardForm.NextButton.OnClick(WizardForm.NextButton);
end;

procedure QuitClick(Sender: TObject);
begin
  WizardForm.CancelButton.OnClick(WizardForm.CancelButton);
end;

{ the Install pill is drawn into the frames (x 470..800, y 452..506 of the 862 x 563 picture).
  The mouse position is read from Windows and turned into a spot on the picture. }
type
  TPt = record
    X, Y: Integer;
  end;

function GetCursorPos(var P: TPt): Boolean; external 'GetCursorPos@user32.dll stdcall';
function ScreenToClient(hWnd: LongWord; var P: TPt): Boolean; external 'ScreenToClient@user32.dll stdcall';

function OnInstall: Boolean;
var
  P: TPt;
  X, Y: Integer;
begin
  Result := False;
  if not Ready then Exit;
  GetCursorPos(P);
  ScreenToClient(WizardForm.WelcomePage.Handle, P);
  X := P.X * 862 div Front.Width;
  Y := P.Y * 563 div Front.Height;
  Result := (X >= 470) and (X <= 800) and (Y >= 452) and (Y <= 506);
end;

procedure StageClick(Sender: TObject);
begin
  if OnInstall then
    GoClick(Sender);
end;
function MakeButton(Fill, TextColor: Integer; OnClk: TNotifyEvent): TPanel;
begin
  Result := TPanel.Create(WizardForm);
  Result.Parent := WizardForm;
  Result.BevelOuter := bvNone;
  Result.ParentBackground := False;
  Result.Color := Fill;
  Result.Font.Name := 'Segoe UI Semibold';
  Result.Font.Size := 11;
  Result.Font.Color := TextColor;
  Result.Cursor := crHand;
  Result.OnClick := OnClk;
end;

function MakeStage: TBitmapImage;
begin
  Result := TBitmapImage.Create(WizardForm);
  Result.Parent := WizardForm.WelcomePage;
  Result.Stretch := False;
  Result.SetBounds(0, 0, WizardForm.WelcomePage.Width, WizardForm.WelcomePage.Height);
  Result.OnClick := @StageClick;
end;

procedure SyncButtons(PageID: Integer);
begin
  GoBtn.Caption := WizardForm.NextButton.Caption;
  GoBtn.Visible := WizardForm.NextButton.Visible and (PageID <> wpWelcome);
  QuitBtn.Caption := WizardForm.CancelButton.Caption;
  QuitBtn.Visible := WizardForm.CancelButton.Visible and (PageID <> wpWelcome);
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = wpReady) or (PageID = wpSelectDir) or (PageID = wpSelectProgramGroup);
end;

procedure InitializeWizard;
begin
  WizardForm.Color := Ink;
  WizardForm.MainPanel.Color := Ink;
  WizardForm.PageNameLabel.Font.Color := clWhite;
  WizardForm.PageDescriptionLabel.Font.Color := Soft;
  WizardForm.InnerPage.Color := Ink;
  WizardForm.WelcomePage.Color := Ink;
  WizardForm.InstallingPage.Color := Ink;
  WizardForm.FinishedPage.Color := Ink;
  WizardForm.WelcomeLabel1.Visible := False;
  WizardForm.WelcomeLabel2.Visible := False;
  WizardForm.WizardBitmapImage.Visible := False;
  WizardForm.WizardBitmapImage2.Visible := False;
  WizardForm.StatusLabel.Font.Color := clWhite;
  WizardForm.FileNameLabel.Font.Color := Soft;
  WizardForm.FinishedHeadingLabel.Font.Color := Ember;
  WizardForm.FinishedLabel.Font.Color := clWhite;

  { flat buttons in the orb's colours for the later pages; the standard grey ones are folded away }
  GoBtn := MakeButton(Ember, clWhite, @GoClick);
  QuitBtn := MakeButton($301D1F, Soft, @QuitClick);
  GoBtn.SetBounds(WizardForm.NextButton.Left - 20, WizardForm.NextButton.Top - 4, WizardForm.NextButton.Width + 26, WizardForm.NextButton.Height + 8);
  QuitBtn.SetBounds(WizardForm.CancelButton.Left, WizardForm.CancelButton.Top - 4, WizardForm.CancelButton.Width + 6, WizardForm.CancelButton.Height + 8);
  WizardForm.NextButton.Width := 0;
  WizardForm.CancelButton.Width := 0;

  Front := MakeStage;
  Back := MakeStage;
  ExtractTemporaryFile('s000.bmp');
  Front.Bitmap.LoadFromFile(ExpandConstant('{tmp}\s000.bmp'));
  Back.Bitmap.LoadFromFile(ExpandConstant('{tmp}\s000.bmp'));
end;

procedure Play;
var
  T0, El, N, Last: LongWord;
begin
  T0 := GetTickCount;
  Last := 99999;
  repeat
    El := GetTickCount - T0;
    N := El * IntroFps div 1000;
    if N >= IntroN then
      N := IntroN - 1;
    if N <> Last then
    begin
      ShowFrame(Format('s%.3d.bmp', [N]));
      Last := N;
    end;
    Sleep(3);
  until El >= IntroN * 1000 div IntroFps;
  ShowFrame('l00.bmp');
  Ready := True;
  WizardForm.NextButton.Enabled := True;
  LoopNo := 0;
  TimerId := SetTimer(0, 0, 100, CreateCallback(@Tick));
end;

{ the intro starts a moment after the window is on screen, so it is seen from its first frame }
procedure StartPlay(H, Msg, Id, Time: LongWord);
begin
  KillTimer(0, StartId);
  StartId := 0;
  Play;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID <> wpWelcome then
  begin
    Ready := False;
    if TimerId <> 0 then
    begin
      KillTimer(0, TimerId);
      TimerId := 0;
    end;
  end;
  SyncButtons(CurPageID);
  if (CurPageID = wpWelcome) and not Played then
  begin
    Played := True;
    WizardForm.NextButton.Enabled := False;
    StartId := SetTimer(0, 0, 700, CreateCallback(@StartPlay));
  end;
end;