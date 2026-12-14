; ─────────────────────────────────────────────────────────────
; MindMath Studio · NSIS 安装器（方案 §10.4）
;
; 设计要点：
;   1. 默认安装到 %LOCALAPPDATA%\Programs\MindMath —— 无需管理员权限；
;   2. 卸载时默认保留用户数据（数据集、模型、项目），需显式确认才删除；
;   3. 检测 WebView2 运行时，缺失时给出可操作的提示。
; ─────────────────────────────────────────────────────────────

!define APP_NAME        "MindMath Studio"
!define APP_EXE         "MindMathStudio.exe"
!define APP_PUBLISHER   "MindMath Studio"
!define APP_VERSION     "2.0.0"
!define APP_ID          "MindMathStudio"
!define UNINST_KEY      "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}"

Name "${APP_NAME}"
OutFile "..\dist\MindMath-Setup-${APP_VERSION}.exe"
Unicode true
SetCompressor /SOLID lzma

InstallDir "$LOCALAPPDATA\Programs\MindMath"
InstallDirRegKey HKCU "Software\${APP_ID}" "InstallDir"
RequestExecutionLevel user

; ── 界面 ────────────────────────────────────────────────────
!include "MUI2.nsh"
!define MUI_ABORTWARNING
!define MUI_ICON "${NSISDIR}\Contrib\Graphics\Icons\modern-install.ico"
!define MUI_UNICON "${NSISDIR}\Contrib\Graphics\Icons\modern-uninstall.ico"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"
!insertmacro MUI_LANGUAGE "English"

; ── 安装 ────────────────────────────────────────────────────
Section "主程序" SEC_MAIN
    SectionIn RO

    ; 关闭正在运行的实例，避免文件占用
    nsExec::Exec 'taskkill /IM "${APP_EXE}" /F'
    Pop $0

    SetOutPath "$INSTDIR"
    File /r "..\dist\MindMathStudio\*.*"

    WriteRegStr HKCU "Software\${APP_ID}" "InstallDir" "$INSTDIR"
    WriteRegStr HKCU "${UNINST_KEY}" "DisplayName"     "${APP_NAME}"
    WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion"  "${APP_VERSION}"
    WriteRegStr HKCU "${UNINST_KEY}" "Publisher"       "${APP_PUBLISHER}"
    WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon"     "$INSTDIR\${APP_EXE}"
    WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" "$\"$INSTDIR\Uninstall.exe$\""
    WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
    WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1

    WriteUninstaller "$INSTDIR\Uninstall.exe"

    CreateDirectory "$SMPROGRAMS\${APP_NAME}"
    CreateShortcut "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}"
    CreateShortcut "$SMPROGRAMS\${APP_NAME}\卸载 ${APP_NAME}.lnk" "$INSTDIR\Uninstall.exe"
    CreateShortcut "$DESKTOP\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}"
SectionEnd

; ── WebView2 运行时检查（缺失仅提示，不阻断）───────────────
Function .onInstSuccess
    ReadRegStr $0 HKLM "SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
    ReadRegStr $1 HKCU "SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
    StrCmp $0 "" 0 done
    StrCmp $1 "" 0 done
    MessageBox MB_OK|MB_ICONINFORMATION \
        "未检测到 Microsoft Edge WebView2 运行时。$\r$\n$\r$\nMindMath Studio 依赖它显示界面。Windows 11 与近期 Windows 10 已内置；若启动报错，请安装 Microsoft Edge WebView2 Runtime 后重试。"
    done:
FunctionEnd

; ── 卸载 ────────────────────────────────────────────────────
Section "Uninstall"
    nsExec::Exec 'taskkill /IM "${APP_EXE}" /F'
    Pop $0

    Delete "$INSTDIR\Uninstall.exe"
    RMDir /r "$INSTDIR"

    Delete "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk"
    Delete "$SMPROGRAMS\${APP_NAME}\卸载 ${APP_NAME}.lnk"
    RMDir  "$SMPROGRAMS\${APP_NAME}"
    Delete "$DESKTOP\${APP_NAME}.lnk"

    DeleteRegKey HKCU "${UNINST_KEY}"
    DeleteRegKey HKCU "Software\${APP_ID}"

    ; 用户数据默认保留：数据集与模型是用户的资产，不能因重装而消失
    MessageBox MB_YESNO|MB_ICONQUESTION \
        "是否同时删除用户数据？$\r$\n$\r$\n位置：$LOCALAPPDATA\MindMath$\r$\n$\r$\n选择「否」将保留数据集、模型与项目，重装后可直接继续使用。" \
        /SD IDNO IDNO keep_data
        RMDir /r "$LOCALAPPDATA\MindMath"
    keep_data:
SectionEnd
