[Setup]
AppId=AIOS-Lab.Clipora
AppName=拾光 Clipora
AppVersion={#ReleaseVersion}
AppVerName=拾光 Clipora {#ReleaseVersion}
AppPublisher=AIOS-Lab
DefaultDirName={localappdata}\Programs\WinClipboardAIEnhancer
DefaultGroupName=拾光 Clipora
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
WizardStyle=modern
AllowNoIcons=yes
SetupIconFile=..\assets\clipora.ico
UninstallDisplayIcon={app}\WinClipboardAIEnhancer.exe
Compression=zip/1
CloseApplications=no
RestartApplications=no
CreateUninstallRegKey=not IsIsolated
UsePreviousAppDir=no
UsePreviousGroup=no
UsePreviousTasks=no
UsePreviousLanguage=no
VersionInfoVersion={#FileVersion}

[Messages]
SetupAppTitle=安装拾光
ButtonBrowse=浏览(&B)…
ButtonWizardBrowse=浏览(&R)…
NameAndVersion=%1 %2
WizardSelectDir=安装位置
SelectDirBrowseLabel=点击「下一步」继续，或点击「浏览」更改文件夹。
DiskSpaceMBLabel=至少需要 [mb] MB 的可用空间。
DirExistsTitle=文件夹已存在
DirExists=文件夹 %1 已存在。要继续安装到这里吗？
BrowseDialogTitle=浏览文件夹
BrowseDialogLabel=选择文件夹后点击「确定」。
WizardSelectProgramGroup=开始菜单
SelectStartMenuFolderDesc=将快捷方式放在哪里？
SelectStartMenuFolderLabel3=将在下方的开始菜单文件夹中创建快捷方式。
SelectStartMenuFolderBrowseLabel=点击「下一步」继续，或点击「浏览」更改文件夹。
NoProgramGroupCheck2=跳过开始菜单快捷方式(&D)
WizardSelectTasks=快捷方式
SelectTasksDesc=是否需要桌面快捷方式？
SelectTasksLabel2=选择需要的选项，然后点击「下一步」。
WizardReady=准备安装
ReadyLabel2a=点击「安装」继续，或点击「上一步」修改设置。
ReadyLabel2b=点击「安装」继续。
ReadyMemoDir=安装位置
ReadyMemoGroup=开始菜单文件夹
ReadyMemoTasks=附加选项
WizardPreparing=正在准备安装
WizardInstalling=正在安装
InstallingLabel=正在安装拾光，请稍候。
StatusCreateDirs=正在创建文件夹…
StatusExtractFiles=正在解压文件…
StatusCreateIcons=正在创建快捷方式…
StatusCreateRegistryEntries=正在保存安装设置…
StatusSavingUninstall=正在保存卸载信息…
StatusRunProgram=正在完成安装…
FinishedHeadingLabel=拾光已安装
FinishedLabelNoIcons=可以从安装目录打开拾光。
ClickFinish=点击「完成」关闭向导。
ExitSetupTitle=退出安装
ExitSetupMessage=安装尚未完成。现在退出安装吗？
UninstallAppTitle=卸载拾光
UninstallAppFullTitle=卸载 %1
ConfirmUninstall=确定卸载 %1 吗？本地历史和录屏文件将保留。
WizardUninstalling=正在卸载
StatusUninstalling=正在卸载 %1…
UninstalledAll=已卸载 %1。
SetupWindowTitle=安装 %1
ButtonNext=下一步(&N) >
ButtonBack=< 上一步(&B)
ButtonCancel=取消
ButtonInstall=安装(&I)
ButtonFinish=完成(&F)
SelectDirLabel3=选择拾光的安装位置。
SelectDirDesc=将拾光安装到哪个文件夹？
ReadyLabel1=准备将拾光安装到当前用户的电脑上。
FinishedLabel=拾光已安装完成。

[Files]
Source: "{#AppBinary}"; DestDir: "{app}"; DestName: "WinClipboardAIEnhancer.exe"; Flags: ignoreversion

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; Flags: unchecked

[Icons]
Name: "{group}\拾光 Clipora"; Filename: "{app}\WinClipboardAIEnhancer.exe"; Check: not IsIsolated
Name: "{userdesktop}\拾光 Clipora"; Filename: "{app}\WinClipboardAIEnhancer.exe"; Tasks: desktopicon; Check: not IsIsolated

[Run]
Filename: "{app}\WinClipboardAIEnhancer.exe"; Description: "启动拾光"; Flags: nowait postinstall skipifsilent

[Code]
function IsIsolated(): Boolean;
begin
  Result := ExpandConstant('{param:ISOLATED|0}') = '1';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if FileExists(ExpandConstant('{app}\portable_mode.flag')) then
    Result := '所选目录是便携版，请选择其他安装位置。';
  if not IsIsolated() and CheckForMutexes('Local\WinClipboardAIEnhancer') then
    Result := '请先从系统托盘退出拾光，再继续安装。';
end;
