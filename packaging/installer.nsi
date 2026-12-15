; KuroCat股票版的 Windows 安装包。编它要有 NSIS 3（免安装版也行）：
;   makensis /INPUTCHARSET UTF8 installer.nsi      （在 packaging 目录里跑，先用 build_exe.py 组装出 release\KuroCat股票版\）
; 装到 %LOCALAPPDATA%\thsSignalPet（按当前用户装，不需要管理员），开始菜单里放一个「KuroCat股票版」。

Unicode true
!include "MUI2.nsh"

!define NAME "KuroCat股票版"
!define VERSION "1.0"
!define DIRNAME "thsSignalPet"

Name "${NAME} ${VERSION}"
OutFile "${NAME}-安装包.exe"
InstallDir "$LOCALAPPDATA\${DIRNAME}"
InstallDirRegKey HKCU "Software\${DIRNAME}" "InstallDir"
RequestExecutionLevel user

!define MUI_ABORTWARNING
!define MUI_ICON "KuroCat股票版.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\${NAME}.exe"
!define MUI_FINISHPAGE_RUN_TEXT "现在就启动 KuroCat股票版"
!insertMacro MUI_PAGE_COMPONENTS
!insertMacro MUI_PAGE_DIRECTORY
!insertMacro MUI_PAGE_INSTFILES
!insertMacro MUI_UNPAGE_INSTFILES
!insertMacro MUI_LANGUAGE "SimpChinese"

Section "KuroCat股票版（主程序）" MAIN
  SectionIn RO
  SetOutPath "$INSTDIR"
  File /r "release\${NAME}\*"
  WriteUninstaller "$INSTDIR\卸载${NAME}.exe"
  WriteRegStr HKCU "Software\${DIRNAME}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${DIRNAME}" "DisplayName" "${NAME}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${DIRNAME}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${DIRNAME}" "Publisher" "thsPrj"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${DIRNAME}" "UninstallString" "$INSTDIR\卸载${NAME}.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${DIRNAME}" "DisplayIcon" "$INSTDIR\${NAME}.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${DIRNAME}" "InstallLocation" "$INSTDIR"
  CreateDirectory "$SMPROGRAMS\${NAME}"
  CreateShortcut "$SMPROGRAMS\${NAME}\${NAME}.lnk" "$INSTDIR\${NAME}.exe"
  CreateShortcut "$SMPROGRAMS\${NAME}\卸载${NAME}.lnk" "$INSTDIR\卸载${NAME}.exe"
SectionEnd

Section "桌面快捷方式" DESKTOP
  CreateShortcut "$DESKTOP\${NAME}.lnk" "$INSTDIR\${NAME}.exe"
SectionEnd

Section /o "开机自动启动" AUTOSTART
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "THSSignalPet" '"$INSTDIR\${NAME}.exe"'
SectionEnd

Section "Uninstall"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "THSSignalPet"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${DIRNAME}"
  DeleteRegKey HKCU "Software\${DIRNAME}"
  Delete "$DESKTOP\${NAME}.lnk"
  RMDir /r "$SMPROGRAMS\${NAME}"
  RMDir /r "$INSTDIR"
SectionEnd
