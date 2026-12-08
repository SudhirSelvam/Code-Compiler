Unicode True
RequestExecutionLevel user
SetCompressor /SOLID lzma
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "WinVer.nsh"

!ifndef APP_DIR
  !error "Build with build_setup.py so the application files and uninstall manifest are checked."
!endif

!define APP_NAME "CodePractice Studio"
!define APP_VERSION "1.0.0"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\CodePracticeStudio"

Name "${APP_NAME}"
OutFile "dist\installer\CodePracticeStudio-Setup-${APP_VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\CodePracticeStudio"
InstallDirRegKey HKCU "${UNINSTALL_KEY}" "InstallLocation"
BrandingText "${APP_NAME}"
Icon "assets\app.ico"
UninstallIcon "assets\app.ico"
VIProductVersion "1.0.0.0"
VIAddVersionKey /LANG=1033 "ProductName" "${APP_NAME}"
VIAddVersionKey /LANG=1033 "FileDescription" "${APP_NAME} Setup"
VIAddVersionKey /LANG=1033 "FileVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=1033 "ProductVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "Sudhir Selvam"

!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "Install CodePractice Studio for your Windows account.$\r$\n$\r$\nPython is included. Java and C require a separate JDK or C compiler.$\r$\n$\r$\nYour saved questions and progress are kept separately from the application."
!define MUI_FINISHPAGE_RUN "$INSTDIR\CodePracticeStudio.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Open CodePractice Studio"
!define MUI_FINISHPAGE_LINK "Project on GitHub"
!define MUI_FINISHPAGE_LINK_LOCATION "https://github.com/SudhirSelvam/Code-Compiler"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "CodePractice Studio requires 64-bit Windows 10 or later."
    Abort
  ${EndIf}
  ${IfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "CodePractice Studio requires Windows 10 or later."
    Abort
  ${EndIf}
FunctionEnd

Section "CodePractice Studio (required)" AppFiles
  SectionIn RO
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  ClearErrors
  File /r "${APP_DIR}\*"
  ${If} ${Errors}
    MessageBox MB_OK|MB_ICONSTOP "The application files could not be installed. Close any running installed copy and try again."
    Abort
  ${EndIf}
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\CodePractice Studio.lnk" "$INSTDIR\CodePracticeStudio.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "Sudhir Selvam"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\CodePracticeStudio.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "EstimatedSize" ${APP_SIZE_KB}
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Section /o "Desktop shortcut" DesktopShortcut
  SetShellVarContext current
  CreateShortcut "$DESKTOP\CodePractice Studio.lnk" "$INSTDIR\CodePracticeStudio.exe"
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  SetOutPath "$TEMP"
  ; Delete only the files this build installed; preserve user-created files and AppData.
  !include "${UNINSTALL_LIST}"
  Delete "$SMPROGRAMS\CodePractice Studio.lnk"
  Delete "$DESKTOP\CodePractice Studio.lnk"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
